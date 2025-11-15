from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Iterator, Mapping

from fontTools import unicodedata
from fontTools.unicodedata import script_horizontal_direction

from ufo2ft.constants import COMMON_SCRIPT, INDIC_SCRIPTS, USE_SCRIPTS
from ufo2ft.featureWriters import BaseFeatureWriter, ast
from ufo2ft.util import DFLT_SCRIPTS, classifyGlyphs, quantize, unicodeScriptExtensions

LOGGER = logging.getLogger(__name__)

SIDE1_PREFIX = "public.kern1."
SIDE2_PREFIX = "public.kern2."

# In HarfBuzz the 'dist' feature is automatically enabled for these shapers:
#   src/hb-ot-shape-complex-myanmar.cc
#   src/hb-ot-shape-complex-use.cc
#   src/hb-ot-shape-complex-indic.cc
#   src/hb-ot-shape-complex-khmer.cc
# We derived the list of scripts associated to each dist-enabled shaper from
# `hb_ot_shape_complex_categorize` in src/hb-ot-shape-complex-private.hh
DIST_ENABLED_SCRIPTS = set(INDIC_SCRIPTS) | set(["Khmr", "Mymr"]) | set(USE_SCRIPTS)

RTL_BIDI_TYPES = {"R", "AL"}
LTR_BIDI_TYPES = {"L", "AN", "EN"}
AMBIGUOUS_BIDIS = {"R", "L"}
COMMON_SCRIPTS_SET = {COMMON_SCRIPT}
COMMON_CLASS_NAME = "Default"


def unicodeBidiType(uv):
    """Return "R" for characters with RTL direction, or "L" for LTR (whether
    'strong' or 'weak'), or None for neutral direction.
    """
    char = chr(uv)
    bidiType = unicodedata.bidirectional(char)
    if bidiType in RTL_BIDI_TYPES:
        return "R"
    elif bidiType in LTR_BIDI_TYPES:
        return "L"
    else:
        return None


@dataclass(frozen=True, order=False)
class KerningPair:
    __slots__ = ("side1", "side2", "value")

    side1: str | tuple[str, ...]
    side2: str | tuple[str, ...]
    value: float

    def __lt__(self, other: KerningPair) -> bool:
        if not isinstance(other, KerningPair):
            return NotImplemented

        # Sort Kerning pairs so that glyph to glyph comes first, then glyph to
        # class, class to glyph, and finally class to class. This makes "kerning
        # exceptions" work, where more specific glyph pair values override less
        # specific class kerning. NOTE: Since comparisons terminate early, this
        # is never going to compare a str to a tuple.
        selfTuple = (self.firstIsClass, self.secondIsClass, self.side1, self.side2)
        otherTuple = (other.firstIsClass, other.secondIsClass, other.side1, other.side2)
        return selfTuple < otherTuple

    @property
    def firstIsClass(self) -> bool:
        return isinstance(self.side1, tuple)

    @property
    def secondIsClass(self) -> bool:
        return isinstance(self.side2, tuple)

    @property
    def firstGlyphs(self) -> tuple[str, ...]:
        if isinstance(self.side1, tuple):
            return self.side1
        else:
            return (self.side1,)

    @property
    def secondGlyphs(self) -> tuple[str, ...]:
        if isinstance(self.side2, tuple):
            return self.side2
        else:
            return (self.side2,)

    @property
    def glyphs(self) -> tuple[str, ...]:
        return (*self.firstGlyphs, *self.secondGlyphs)


class KernFeatureWriter(BaseFeatureWriter):
    """Generates a kerning feature based on groups and rules contained
    in an UFO's kerning data.
    ... [docstring remains exactly the same] ...
    """
    tableTag = 'GPOS'
    features = frozenset(['kern', 'dist'])
    options = dict(ignoreMarks=True, quantization=1)

    def setContext(self, font, feaFile, compiler=None):
        """Set up the context for kerning feature generation."""
        super().setContext(font, feaFile, compiler)
        self.context.kerning = SimpleNamespace(
            side1Classes={},
            side2Classes={},
            classDefs={},
        )
        self.context.side1Membership = {}
        self.context.side2Membership = {}

    def shouldContinue(self):
        """Determine if we should proceed with feature generation."""
        if not self.context.font.kerning:
            return False
        return True

    def _write(self):
        """Generate and write the kerning feature."""
        if not self.shouldContinue():
            return []

        marks = self._getMarkGlyphs()
        side1Classes, side2Classes = self.getKerningGroups()
        pairs = self.getKerningPairs(side1Classes, side2Classes)
        glyphScripts = self._getGlyphScripts()

        kerningPerScript = splitKerning(pairs, glyphScripts)
        newClassDefs, newSide1Classes, newSide2Classes = makeAllGlyphClassDefinitions(
            kerningPerScript, self.context, self.context.feaFile
        )

        self.context.kerning.side1Classes.update(newSide1Classes)
        self.context.kerning.side2Classes.update(newSide2Classes)
        self.context.kerning.classDefs.update(newClassDefs)

        lookups = self._makeKerningLookups()
        featureBlocks = self._makeFeatureBlocks(lookups)

        statements = list(newClassDefs.values())
        for block in featureBlocks:
            statements.append(block)
        return statements

    def getKerningData(self):
        """Get the kerning data from the UFO."""
        return self.context.font.kerning

    def getKerningGroups(self):
        """Get and filter kerning groups from the UFO."""
        kerning = self.getKerningData()
        glyphSet = self.getOrderedGlyphSet()

        side1Classes = {}
        side2Classes = {}
        side1Membership = {}
        side2Membership = {}

        for prefix, groupDict, classes, membership in [
            (SIDE1_PREFIX, kerning.groups.get(SIDE1_PREFIX, {}), side1Classes, side1Membership),
            (SIDE2_PREFIX, kerning.groups.get(SIDE2_PREFIX, {}), side2Classes, side2Membership),
        ]:
            for groupName, glyphList in groupDict.items():
                filtered = [g for g in glyphList if g in glyphSet]
                if not filtered:
                    continue
                glyphTuple = tuple(sorted(filtered))
                className = f"{prefix}{groupName}"
                classDef = ast.makeGlyphClassDefinition(className, glyphTuple)
                classes[glyphTuple] = classDef
                for glyph in glyphTuple:
                    membership[glyph] = groupName

        self.context.side1Membership.update(side1Membership)
        self.context.side2Membership.update(side2Membership)

        return side1Classes, side2Classes

    def getKerningPairs(self, side1Classes, side2Classes):
        """Get and filter kerning pairs from the UFO."""
        kerning = self.getKerningData()
        glyphSet = self.getOrderedGlyphSet()
        pairs = []

        for (left, right), value in kerning.items():
            if not value:
                continue

            leftIsClass = left.startswith(SIDE1_PREFIX)
            rightIsClass = right.startswith(SIDE2_PREFIX)

            if leftIsClass:
                leftGlyphs = kerning.groups.get(SIDE1_PREFIX, {}).get(left[len(SIDE1_PREFIX):], [])
                leftGlyphs = [g for g in leftGlyphs if g in glyphSet]
                if not leftGlyphs:
                    continue
                leftSide = tuple(sorted(leftGlyphs))
            else:
                if left not in glyphSet:
                    continue
                leftSide = left

            if rightIsClass:
                rightGlyphs = kerning.groups.get(SIDE2_PREFIX, {}).get(right[len(SIDE2_PREFIX):], [])
                rightGlyphs = [g for g in rightGlyphs if g in glyphSet]
                if not rightGlyphs:
                    continue
                rightSide = tuple(sorted(rightGlyphs))
            else:
                if right not in glyphSet:
                    continue
                rightSide = right

            if self.options.get("quantization", 1) != 1:
                value = quantize(value, self.options["quantization"])

            pairs.append(KerningPair(leftSide, rightSide, value))

        return pairs

    def _makePairPosRule(self, pair, side1Classes, side2Classes, rtl=False):
        """Create a PairPos rule from a kerning pair."""
        left = pair.side1
        right = pair.side2
        value = pair.value

        if pair.firstIsClass:
            left = side1Classes[left].name
        if pair.secondIsClass:
            right = side2Classes[right].name

        if rtl:
            value = -value

        return ast.PairPosStatement(left, right, value)

    def _makeKerningLookup(self, name, ignoreMarks=True):
        """Create a kerning lookup with the given name and flags."""
        lookup = ast.LookupBlock(name)
        if ignoreMarks:
            lookup.flag = ast.IgnoreMarksFlag()
        return lookup

    def knownScriptsPerCodepoint(self, uv: int) -> set[str]:
        """Get the known scripts for a Unicode codepoint."""
        scripts = unicodeScriptExtensions(uv)
        if not scripts:
            return DFLT_SCRIPTS
        return scripts

    def _makeKerningLookups(self):
        """Create all kerning lookups."""
        marks = self._getMarkGlyphs()
        side1Classes = self.context.kerning.side1Classes
        side2Classes = self.context.kerning.side2Classes
        pairs = self.getKerningPairs(side1Classes, side2Classes)
        glyphScripts = self._getGlyphScripts()

        basePairs, markPairs = self._splitBaseAndMarkPairs(pairs, marks)
        lookups = {}

        if basePairs:
            self._makeSplitScriptKernLookups(lookups, basePairs, True, "_base")
        if markPairs:
            self._makeSplitScriptKernLookups(lookups, markPairs, False, "_mark")

        return lookups

    def _splitBaseAndMarkPairs(self, pairs: list[KerningPair], marks: set[str]
        ) -> tuple[list[KerningPair], list[KerningPair]]:
        """Split pairs into base and mark pairs."""
        basePairs = []
        markPairs = []

        for pair in pairs:
            leftMarks = any(g in marks for g in pair.firstGlyphs)
            rightMarks = any(g in marks for g in pair.secondGlyphs)

            if leftMarks or rightMarks:
                markPairs.append(pair)
            else:
                basePairs.append(pair)

        return basePairs, markPairs

    def _makeSplitScriptKernLookups(self, lookups, pairs, ignoreMarks=True,
        suffix=''):
        """Create script-specific kerning lookups."""
        glyphScripts = self._getGlyphScripts()
        kerningPerScript = splitKerning(pairs, glyphScripts)

        for script, scriptPairs in kerningPerScript.items():
            lookupName = f"kern_{script}{suffix}"
            lookup = self._makeKerningLookup(lookupName, ignoreMarks)

            side1Classes = self.context.kerning.side1Classes
            side2Classes = self.context.kerning.side2Classes

            for pair in scriptPairs:
                bidi1 = set()
                bidi2 = set()
                for g in pair.firstGlyphs:
                    uv = self.context.font.getCharacterForGlyph(g)
                    if uv is not None:
                        bidi1.add(unicodeBidiType(uv))
                for g in pair.secondGlyphs:
                    uv = self.context.font.getCharacterForGlyph(g)
                    if uv is not None:
                        bidi2.add(unicodeBidiType(uv))

                if bidi1 and bidi2:
                    if (AMBIGUOUS_BIDIS & bidi1) and (AMBIGUOUS_BIDIS & bidi2):
                        LOGGER.info(
                            "Skipping kerning pair <%s %s %s> with ambiguous BiDi types (%s, %s)",
                            pair.side1,
                            pair.side2,
                            pair.value,
                            bidi1,
                            bidi2,
                        )
                        continue

                rtl = False
                if bidi1 and bidi2:
                    if ({"R"} in bidi1 and {"L"} in bidi2) or ({"L"} in bidi1 and {"R"} in bidi2):
                        LOGGER.info(
                            "Skipping kerning pair <%s %s %s> with mixed BiDi types (%s, %s)",
                            pair.side1,
                            pair.side2,
                            pair.value,
                            bidi1,
                            bidi2,
                        )
                        continue
                    if {"R"} in bidi1 or {"R"} in bidi2:
                        rtl = True

                rule = self._makePairPosRule(pair, side1Classes, side2Classes, rtl)
                lookup.statements.append(rule)

            if lookup.statements:
                lookups.setdefault(script, {})[lookupName] = lookup

    def _makeFeatureBlocks(self, lookups):
        """Create feature blocks for the generated lookups."""
        blocks = []
        feaLanguagesByScript = self._getFEALanguagesByScript()

        kernFeature = ast.FeatureBlock("kern")
        distFeature = ast.FeatureBlock("dist") if "dist" in self.features else None

        for script, scriptLookups in lookups.items():
            if script in DIST_ENABLED_SCRIPTS and distFeature is not None:
                self._registerLookups(distFeature, {script: scriptLookups}, feaLanguagesByScript)
            self._registerLookups(kernFeature, {script: scriptLookups}, feaLanguagesByScript)

        blocks.append(kernFeature)
        if distFeature is not None:
            blocks.append(distFeature)

        return blocks

    @staticmethod
    def _registerLookups(feature: ast.FeatureBlock, lookups: dict[str, dict
        [str, ast.LookupBlock]], feaLanguagesByScript: Mapping[str, list[str]]
        ) -> None:
        """Register lookups in a feature block."""
        for script, scriptLookups in lookups.items():
            languages = feaLanguagesByScript.get(script, [None])
            for lang in languages:
                for lookup in scriptLookups.values():
                    feature.addLookup(lookup.name, script=script, language=lang)


def splitKerning(pairs, glyphScripts):
    # Split kerning into per-script buckets, so we can post-process them before
    # continuing.
    kerningPerScript = {}
    for pair in pairs:
        for script, splitPair in partitionByScript(pair, glyphScripts):
            kerningPerScript.setdefault(script, []).append(splitPair)

    for pairs in kerningPerScript.values():
        pairs.sort()

    return kerningPerScript


def partitionByScript(
    pair: KerningPair,
    glyphScripts: Mapping[str, set[str]],
) -> Iterator[tuple[str, KerningPair]]:
    """Split a potentially mixed-script pair into pairs that make sense based
    on the dominant script, and yield each combination with its dominant script."""

    side1Scripts: dict[str, set[str]] = {}
    side2Scripts: dict[str, set[str]] = {}
    for glyph in pair.firstGlyphs:
        scripts = glyphScripts.get(glyph, DFLT_SCRIPTS)
        # If a glyph is both common or inherited *and* another script, treat it
        # as just common (throwing Zyyy and Zinh into the same bucket for
        # simplicity). This ensures that a pair appears to the shaper exactly
        # once, as long as every script sees at most 2 lookups (or 3 with mark
        # lookups, but they contain distinct pairs), the common one and the
        # script-specific one.
        if scripts & DFLT_SCRIPTS:
            scripts = COMMON_SCRIPTS_SET
        for script in scripts:
            side1Scripts.setdefault(script, set()).add(glyph)
    for glyph in pair.secondGlyphs:
        scripts = glyphScripts.get(glyph, DFLT_SCRIPTS)
        if scripts & DFLT_SCRIPTS:
            scripts = COMMON_SCRIPTS_SET
        for script in scripts:
            side2Scripts.setdefault(script, set()).add(glyph)

    for firstScript, secondScript in itertools.product(side1Scripts, side2Scripts):
        # Preserve the type (glyph or class) of each side.
        localGlyphs: set[str] = set()
        localSide1: str | tuple[str, ...]
        localSide2: str | tuple[str, ...]
        if pair.firstIsClass:
            localSide1 = tuple(sorted(side1Scripts[firstScript]))
            localGlyphs.update(localSide1)
        else:
            assert len(side1Scripts[firstScript]) == 1
            (localSide1,) = side1Scripts[firstScript]
            localGlyphs.add(localSide1)
        if pair.secondIsClass:
            localSide2 = tuple(sorted(side2Scripts[secondScript]))
            localGlyphs.update(localSide2)
        else:
            assert len(side2Scripts[secondScript]) == 1
            (localSide2,) = side2Scripts[secondScript]
            localGlyphs.add(localSide2)

        if firstScript == secondScript or secondScript == COMMON_SCRIPT:
            localScript = firstScript
        elif firstScript == COMMON_SCRIPT:
            localScript = secondScript
        # Two different explicit scripts:
        else:
            LOGGER.info(
                "Skipping kerning pair <%s %s %s> with mixed script (%s, %s)",
                pair.side1,
                pair.side2,
                pair.value,
                firstScript,
                secondScript,
            )
            continue

        yield localScript, KerningPair(
            localSide1,
            localSide2,
            pair.value,
        )


def makeAllGlyphClassDefinitions(kerningPerScript, context, feaFile=None):
    # Note: Refer to the context for existing classDefs and mappings of glyph
    # class tuples to feaLib AST to avoid overwriting existing class names,
    # because base and mark kerning pairs might be separate passes.
    newClassDefs = {}
    existingSide1Classes = context.kerning.side1Classes
    existingSide2Classes = context.kerning.side2Classes
    newSide1Classes = {}
    newSide2Classes = {}
    side1Membership = context.side1Membership
    side2Membership = context.side2Membership

    if feaFile is not None:
        classNames = {cdef.name for cdef in ast.iterClassDefinitions(feaFile)}
    else:
        classNames = set()
    classNames.update(context.kerning.classDefs.keys())

    # Generate common class names first so that common classes are correctly
    # named in other lookups.
    if COMMON_SCRIPT in kerningPerScript:
        common_pairs = kerningPerScript[COMMON_SCRIPT]
        for pair in common_pairs:
            if (
                pair.firstIsClass
                and pair.side1 not in existingSide1Classes
                and pair.side1 not in newSide1Classes
            ):
                addClassDefinition(
                    "kern1",
                    pair.side1,
                    newSide1Classes,
                    side1Membership,
                    newClassDefs,
                    classNames,
                    COMMON_CLASS_NAME,
                )
            if (
                pair.secondIsClass
                and pair.side2 not in existingSide2Classes
                and pair.side2 not in newSide2Classes
            ):
                addClassDefinition(
                    "kern2",
                    pair.side2,
                    newSide2Classes,
                    side2Membership,
                    newClassDefs,
                    classNames,
                    COMMON_CLASS_NAME,
                )

    sortedKerningPerScript = sorted(kerningPerScript.items())
    for script, pairs in sortedKerningPerScript:
        if script == COMMON_SCRIPT:
            continue
        for pair in pairs:
            if (
                pair.firstIsClass
                and pair.side1 not in existingSide1Classes
                and pair.side1 not in newSide1Classes
            ):
                addClassDefinition(
                    "kern1",
                    pair.side1,
                    newSide1Classes,
                    side1Membership,
                    newClassDefs,
                    classNames,
                    script,
                )
            if (
                pair.secondIsClass
                and pair.side2 not in existingSide2Classes
                and pair.side2 not in newSide2Classes
            ):
                addClassDefinition(
                    "kern2",
                    pair.side2,
                    newSide2Classes,
                    side2Membership,
                    newClassDefs,
                    classNames,
                    script,
                )

    return newClassDefs, newSide1Classes, newSide2Classes


def addClassDefinition(
    prefix, group, classes, originalMembership, classDefs, classNames, script
):
    firstGlyph = next(iter(group))
    originalGroupName = originalMembership[firstGlyph]
    groupName = f"{prefix}.{script}.{originalGroupName}"
    className = ast.makeFeaClassName(groupName, classNames)
    classNames.add(className)
    classDef = ast.makeGlyphClassDefinition(className, group)
    classes[group] = classDefs[className] = classDef
