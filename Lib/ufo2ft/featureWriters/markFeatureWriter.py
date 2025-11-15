import itertools
import re
from collections import OrderedDict, defaultdict
from functools import partial

from fontTools.misc.fixedTools import otRound

from ufo2ft.constants import INDIC_SCRIPTS, USE_SCRIPTS
from ufo2ft.featureWriters import BaseFeatureWriter, ast
from ufo2ft.util import (
    classifyGlyphs,
    quantize,
    unicodeInScripts,
    unicodeScriptExtensions,
)


class AbstractMarkPos:
    """Object containing all the mark attachments for glyph 'name'.
    The 'marks' is a list of NamedAnchor objects.
    Provides methods to filter marks given some callable, and convert
    itself to feaLib AST 'pos' statements for mark2base, mark2liga and
    mark2mark lookups.
    """

    Statement = None

    def __init__(self, name, marks):
        self.name = name
        self.marks = marks

    def _filterMarks(self, include):
        return [anchor for anchor in self.marks if include(anchor)]

    def _marksAsAST(self):
        return [
            (ast.Anchor(x=otRound(anchor.x), y=otRound(anchor.y)), anchor.markClass)
            for anchor in sorted(self.marks, key=lambda a: a.name)
        ]

    def asAST(self):
        marks = self._marksAsAST()
        return self.Statement(ast.GlyphName(self.name), marks)

    def __str__(self):
        return self.asAST().asFea()  # pragma: no cover

    def filter(self, include):
        marks = self._filterMarks(include)
        return self.__class__(self.name, marks) if any(marks) else None

    def getMarkGlyphToMarkClasses(self):
        """Return a list of pairs (markGlyph, markClasses)."""
        markGlyphToMarkClasses = defaultdict(set)
        for namedAnchor in self.marks:
            for markGlyph in namedAnchor.markClass.glyphs:
                markGlyphToMarkClasses[markGlyph].add(namedAnchor.markClass.name)
        return markGlyphToMarkClasses.items()


class MarkToBasePos(AbstractMarkPos):
    Statement = ast.MarkBasePosStatement


class MarkToMarkPos(AbstractMarkPos):
    Statement = ast.MarkMarkPosStatement


class MarkToLigaPos(AbstractMarkPos):
    Statement = ast.MarkLigPosStatement

    def _filterMarks(self, include):
        return [
            [anchor for anchor in component if include(anchor)]
            for component in self.marks
        ]

    def _marksAsAST(self):
        return [
            [
                (ast.Anchor(x=otRound(anchor.x), y=otRound(anchor.y)), anchor.markClass)
                for anchor in sorted(component, key=lambda a: a.name)
            ]
            for component in self.marks
        ]

    def getMarkGlyphToMarkClasses(self):
        """Return a list of pairs (markGlyph, markClasses)."""
        markGlyphToMarkClasses = defaultdict(set)
        for component in self.marks:
            for namedAnchor in component:
                for markGlyph in namedAnchor.markClass.glyphs:
                    markGlyphToMarkClasses[markGlyph].add(namedAnchor.markClass.name)
        return markGlyphToMarkClasses.items()


MARK_PREFIX = LIGA_SEPARATOR = "_"
LIGA_NUM_RE = re.compile(r".*?(\d+)$")


def parseAnchorName(
    anchorName,
    markPrefix=MARK_PREFIX,
    ligaSeparator=LIGA_SEPARATOR,
    ligaNumRE=LIGA_NUM_RE,
    ignoreRE=None,
):
    """Parse anchor name and return a tuple that specifies:
    1) whether the anchor is a "mark" anchor (bool);
    2) the "key" name of the anchor, i.e. the name after stripping all the
       prefixes and suffixes, which identifies the class it belongs to (str);
    3) An optional number (int), starting from 1, which identifies that index
       of the ligature component the anchor refers to.

    The 'ignoreRE' argument is an optional regex pattern (str) identifying
    sub-strings in the anchor name that should be ignored when parsing the
    three elements above.
    """
    number = None
    if ignoreRE is not None:
        anchorName = re.sub(ignoreRE, "", anchorName)

    m = ligaNumRE.match(anchorName)
    if not m:
        key = anchorName
    else:
        number = m.group(1)
        key = anchorName.rstrip(number)
        separator = ligaSeparator
        if key.endswith(separator):
            assert separator
            key = key[: -len(separator)]
            number = int(number)
        else:
            # not a valid ligature anchor name
            key = anchorName
            number = None

    if anchorName.startswith(markPrefix) and key:
        if number is not None:
            raise ValueError("mark anchor cannot be numbered: %r" % anchorName)
        isMark = True
        key = key[len(markPrefix) :]
        if not key:
            raise ValueError("mark anchor key is nil: %r" % anchorName)
    else:
        isMark = False

    return isMark, key, number


class NamedAnchor:
    """A position with a name, and an associated markClass."""

    __slots__ = ("name", "x", "y", "isMark", "key", "number", "markClass")

    # subclasses can customize these to use different anchor naming schemes
    markPrefix = MARK_PREFIX
    ignoreRE = None
    ligaSeparator = LIGA_SEPARATOR
    ligaNumRE = LIGA_NUM_RE

    def __init__(self, name, x, y, markClass=None):
        self.name = name
        self.x = x
        self.y = y
        isMark, key, number = parseAnchorName(
            name,
            markPrefix=self.markPrefix,
            ligaSeparator=self.ligaSeparator,
            ligaNumRE=self.ligaNumRE,
            ignoreRE=self.ignoreRE,
        )
        if number is not None:
            if number < 1:
                raise ValueError("ligature component indexes must start from 1")
        else:
            assert key, name
        self.isMark = isMark
        self.key = key
        self.number = number
        self.markClass = markClass

    @property
    def markAnchorName(self):
        return self.markPrefix + self.key

    def __repr__(self):
        items = ("{}={!r}".format(k, getattr(self, k)) for k in ("name", "x", "y"))
        return "%s(%s)" % (type(self).__name__, ", ".join(items))


def colorGraph(adjacency):
    """Color the graph defined by the provided adjacency lists.
    The input is a dict of iterables. Each entry of the dict is one vertex,
    and the value is a list of neighbours of that vertex.
    The input graph is expected to be undirected and the input should reflect
    that (have symmetric adjacency for A -> B and B -> A).
    Vertices that don't have neighbours should still be present in the input.

    The output is a list of lists, each list being one color assignment,
    and its members being vertices.
    """
    # Basic implementation
    # https://en.wikipedia.org/wiki/Greedy_coloring
    colors = dict()
    # Sorted for reproducibility, probably not the optimal vertex order
    for node in sorted(adjacency):
        usedNeighbourColors = {
            colors[neighbour] for neighbour in adjacency[node] if neighbour in colors
        }
        colors[node] = firstAvailable(usedNeighbourColors)
    groups = defaultdict(list)
    for node, color in colors.items():
        groups[color].append(node)
    return list(groups.values())


def firstAvailable(colorSet):
    """Return smallest non-negative integer not in the given set of colors."""
    count = 0
    while True:
        if count not in colorSet:
            return count
        count += 1


class MarkFeatureWriter(BaseFeatureWriter):
    """Generates a mark, mkmk, abvm and blwm features based on glyph anchors.

    The default mode is 'skip': i.e. if any of the supported features is
    already present in the feature file, it is not generated again.

    The optional 'append' mode will add extra lookups to already existing
    features, if any. New markClass definitions with unique names are
    generated when the mark anchors from UFO glyphs are different from those
    already defined in the feature file, otherwise the existing markClass
    definitions are reused in the newly appended lookups.

    Anchors prefixed with "_" are considered mark anchors; any glyph
    containing those is as such considered a mark glyph, thus added to
    markClass definitions, and in mark-to-mark lookups (if the glyph also
    contains other non-underscore-prefixed anchors).

    Anchors suffixed with a number, e.g. "top_1", "bottom_2", etc., are used
    for ligature glyphs. The number refers to the index (counting from 1) of
    the ligature component where the mark is meant to be attached.

    It is possible that a ligature component has no marks defined, in which
    case one can have an anchor with an empty name and only the number (e.g.
    '_3'), which is encoded as '<anchor NULL>' in the generated 'pos ligature'
    statement.

    If the glyph set contains glyphs whose unicode codepoint's script extension
    property intersects with one of the scripts which are processed by the Indic,
    USE, or Khmer complex shapers, then the "abvm" and "blwm" features are also
    generated for those glyphs, as well as for alternate glyphs only accessible
    via GSUB substitutions.

    The "abvm" (above-base marks) and "blwm" (below-base marks) features
    include all mark2base, mark2liga and mark2mark attachments for Indic/USE/Khmer
    glyphs containing anchors from predefined lists of "above" and "below" anchor
    names (see below). If these glyphs contain anchors with names not in those
    lists, the anchors' vertical position relative to the half of the UPEM
    square is used to decide whether they are considered above or below.

    If the `quantization` argument is given in the filter options, the resulting
    anchors are rounded to the nearest multiple of the quantization value.
    """
    options = dict(quantization=1)
    tableTag = 'GPOS'
    features = frozenset(['mark', 'mkmk', 'abvm', 'blwm'])
    NamedAnchor = NamedAnchor
    markClassPrefix = 'MC'
    abvmAnchorNames = {'top', 'topleft', 'topright', 'candra', 'bindu',
        'candrabindu', 'imatra'}
    blwmAnchorNames = {'bottom', 'bottomleft', 'bottomright', 'nukta'}
    scriptsUsingAbvm = set(INDIC_SCRIPTS + USE_SCRIPTS + ['Khmr'])
    anchorSortKey = {'_bottom': -2, '_top': -1}

    def setContext(self, font, feaFile, compiler=None):
        """Set the font, feature file and compiler context."""
        super().setContext(font, feaFile, compiler)
        self.context.font = font
        self.context.feaFile = feaFile
        self.context.compiler = compiler
        self.context.markClasses = OrderedDict()
        self.context.baseAnchors = {}
        self.context.ligaAnchors = {}
        self.context.markAnchors = {}
        self.context.markGlyphs = set()
        self.context.baseGlyphs = set()
        self.context.ligaGlyphs = set()
        self.context.markToBase = []
        self.context.markToMark = []
        self.context.markToLiga = []

    def shouldContinue(self):
        """Return True if we should continue generating features."""
        return True

    def _getAnchorLists(self):
        """Return lists of anchors grouped by glyph name."""
        anchors = defaultdict(list)
        for glyphName in self.context.font.keys():
            glyph = self.context.font[glyphName]
            for anchor in glyph.anchors:
                namedAnchor = self.NamedAnchor(anchor.name, anchor.x, anchor.y)
                anchors[glyphName].append(namedAnchor)
        return anchors

    def _getAnchorPairs(self):
        """Return pairs of anchors that share the same name."""
        anchorPairs = defaultdict(list)
        anchors = self._getAnchorLists()
        for glyphName, namedAnchors in anchors.items():
            for namedAnchor in namedAnchors:
                anchorPairs[namedAnchor.key].append((glyphName, namedAnchor))
        return anchorPairs

    def _pruneUnusedAnchors(self):
        """Remove anchors that aren't used in any mark classes."""
        usedAnchors = set()
        for markClass in self.context.markClasses.values():
            for glyphName, x, y in markClass.glyphs:
                usedAnchors.add((glyphName, x, y))
        
        for glyphName in list(self.context.markAnchors.keys()):
            self.context.markAnchors[glyphName] = [
                a for a in self.context.markAnchors[glyphName]
                if (glyphName, a.x, a.y) in usedAnchors
            ]
            if not self.context.markAnchors[glyphName]:
                del self.context.markAnchors[glyphName]

    def _groupMarkGlyphsByAnchor(self):
        """Group mark glyphs by their anchor names."""
        anchorGroups = defaultdict(list)
        for glyphName, anchors in self.context.markAnchors.items():
            for anchor in anchors:
                anchorGroups[anchor.key].append((glyphName, anchor))
        return anchorGroups

    def _makeMarkClassDefinitions(self):
        """Create mark class definitions from mark anchors."""
        anchorGroups = self._groupMarkGlyphsByAnchor()
        for key, glyphAnchors in anchorGroups.items():
            className = self.markClassPrefix + key
            markClass = ast.MarkClass(className)
            for glyphName, anchor in glyphAnchors:
                x = quantize(anchor.x, self.options.quantization)
                y = quantize(anchor.y, self.options.quantization)
                markClass.addGlyph(glyphName, x, y)
                anchor.markClass = markClass
            self.context.markClasses[className] = markClass

    def _defineMarkClass(self, glyphName, x, y, className, markClasses):
        """Define a mark class for the given glyph and position."""
        if className not in markClasses:
            markClasses[className] = ast.MarkClass(className)
        markClasses[className].addGlyph(glyphName, x, y)

    @staticmethod
    def _anchorsAreEqual(a1, a2):
        """Return True if two anchors are considered equal."""
        return a1.x == a2.x and a1.y == a2.y

    def _setBaseAnchorMarkClasses(self):
        """Set mark classes for base anchors."""
        for glyphName, anchors in self.context.baseAnchors.items():
            for anchor in anchors:
                if anchor.markClass is None:
                    for markClass in self.context.markClasses.values():
                        for markGlyph, x, y in markClass.glyphs:
                            if self._anchorsAreEqual(anchor, NamedAnchor(None, x, y)):
                                anchor.markClass = markClass
                                break

    def _groupMarkClasses(self, markGlyphToMarkClasses):
        """Group mark classes that can be used interchangeably."""
        adjacency = defaultdict(set)
        for markGlyph, markClasses in markGlyphToMarkClasses:
            for mc1, mc2 in itertools.combinations(markClasses, 2):
                adjacency[mc1].add(mc2)
                adjacency[mc2].add(mc1)
        return colorGraph(adjacency)

    def _logIfAmbiguous(self, attachments, groupedMarkClasses):
        """Warn about ambiguous situations and log the current resolution."""
        for attachment in attachments:
            markGlyphToMarkClasses = list(attachment.getMarkGlyphToMarkClasses())
            for markGlyph, markClasses in markGlyphToMarkClasses:
                if len(markClasses) > 1:
                    self.log.warning(
                        "Ambiguous mark attachment for glyph %s: "
                        "multiple mark classes %s can be used",
                        markGlyph, sorted(markClasses)
                    )

    def _removeClassPrefix(self, markClass):
        """Remove the mark class prefix from the class name."""
        if markClass.name.startswith(self.markClassPrefix):
            return markClass.name[len(self.markClassPrefix):]
        return markClass.name

    def _groupAttachments(self, attachments):
        """Group attachments so no group contains conflicting mark classes."""
        markGlyphToMarkClasses = []
        for attachment in attachments:
            markGlyphToMarkClasses.extend(attachment.getMarkGlyphToMarkClasses())
        groupedMarkClasses = self._groupMarkClasses(markGlyphToMarkClasses)
        self._logIfAmbiguous(attachments, groupedMarkClasses)
        
        groups = []
        for colorGroup in groupedMarkClasses:
            group = []
            for attachment in attachments:
                attachmentMarkClasses = {
                    self._removeClassPrefix(mc)
                    for mc in attachment.getMarkGlyphToMarkClasses()
                }
                if any(mc in colorGroup for mc in attachmentMarkClasses):
                    group.append(attachment)
            if group:
                groups.append(group)
        return groups

    def _makeMarkToBaseAttachments(self):
        """Create mark-to-base attachment statements."""
        for glyphName, anchors in self.context.baseAnchors.items():
            marks = [a for a in anchors if a.isMark]
            if marks:
                self.context.markToBase.append(MarkToBasePos(glyphName, marks))

    def _makeMarkToMarkAttachments(self):
        """Create mark-to-mark attachment statements."""
        for glyphName, anchors in self.context.markAnchors.items():
            baseAnchors = [a for a in anchors if not a.isMark]
            if baseAnchors:
                for baseAnchor in baseAnchors:
                    marks = [a for a in anchors if a.isMark and a != baseAnchor]
                    if marks:
                        self.context.markToMark.append(
                            MarkToMarkPos(glyphName, marks)
                        )

    def _makeMarkToLigaAttachments(self):
        """Create mark-to-ligature attachment statements."""
        for glyphName, components in self.context.ligaAnchors.items():
            marks = []
            for component in components:
                componentMarks = [a for a in component if a.isMark]
                if componentMarks:
                    marks.append(componentMarks)
            if marks:
                self.context.markToLiga.append(MarkToLigaPos(glyphName, marks))

    @staticmethod
    def _iterAttachments(attachments, include=None, marksFilter=None):
        """Iterate through attachments, optionally filtering them."""
        for attachment in attachments:
            filtered = attachment.filter(include)
            if filtered is not None:
                if marksFilter is not None:
                    filtered = filtered.filter(marksFilter)
                    if filtered is not None:
                        yield filtered
                else:
                    yield filtered

    def _makeMarkLookup(self, lookupName, attachments, include, marksFilter=None):
        """Create a mark positioning lookup."""
        lookup = ast.Lookup(lookupName)
        for attachment in self._iterAttachments(attachments, include, marksFilter):
            lookup.add(attachment.asAST())
        return lookup

    def _makeMarkFilteringSetClass(self, lookupName, attachments, markClass, include):
        """Create a lookup that filters marks by class."""
        def marksFilter(anchor):
            return anchor.markClass.name == markClass.name
        return self._makeMarkLookup(lookupName, attachments, include, marksFilter)

    def _makeMarkToMarkLookup(self, anchorName, attachments, include, marksFilter=None, featureTag=None):
        """Create a mark-to-mark lookup for a specific anchor."""
        def anchorFilter(anchor):
            return anchor.key == anchorName
        lookup = self._makeMarkLookup(
            f"{featureTag}_{anchorName}", attachments, include, marksFilter
        )
        return lookup

    def _makeMarkFeature(self, include):
        """Create the 'mark' feature."""
        feature = ast.Feature("mark")
        groups = self._groupAttachments(self.context.markToBase)
        for i, group in enumerate(groups, 1):
            lookup = self._makeMarkLookup(f"mark_base_{i}", group, include)
            feature.add(lookup)
        return feature

    def _makeMkmkFeature(self, include):
        """Create the 'mkmk' feature."""
        feature = ast.Feature("mkmk")
        groups = self._groupAttachments(self.context.markToMark)
        for i, group in enumerate(groups, 1):
            lookup = self._makeMarkLookup(f"mkmk_{i}", group, include)
            feature.add(lookup)
        return feature

    def _isAboveMark(self, anchor):
        """Return True if the anchor is considered an above mark."""
        if anchor.key in self.abvmAnchorNames:
            return True
        if anchor.key in self.blwmAnchorNames:
            return False
        return anchor.y >= self.context.font.info.unitsPerEm / 2

    def _isBelowMark(self, anchor):
        """Return True if the anchor is considered a below mark."""
        if anchor.key in self.blwmAnchorNames:
            return True
        if anchor.key in self.abvmAnchorNames:
            return False
        return anchor.y < self.context.font.info.unitsPerEm / 2

    def _makeAbvmOrBlwmFeature(self, tag, include):
        """Create either 'abvm' or 'blwm' feature."""
        feature = ast.Feature(tag)
        isAbove = tag == "abvm"
        
        def marksFilter(anchor):
            return self._isAboveMark(anchor) if isAbove else self._isBelowMark(anchor)
        
        # Add mark-to-base
        groups = self._groupAttachments(self.context.markToBase)
        for i, group in enumerate(groups, 1):
            lookup = self._makeMarkLookup(
                f"{tag}_base_{i}", group, include, marksFilter
            )
            feature.add(lookup)
        
        # Add mark-to-liga
        groups = self._groupAttachments(self.context.markToLiga)
        for i, group in enumerate(groups, 1):
            lookup = self._makeMarkLookup(
                f"{tag}_liga_{i}", group, include, marksFilter
            )
            feature.add(lookup)
        
        # Add mark-to-mark
        groups = self._groupAttachments(self.context.markToMark)
        for i, group in enumerate(groups, 1):
            lookup = self._makeMarkLookup(
                f"{tag}_mark_{i}", group, include, marksFilter
            )
            feature.add(lookup)
        
        return feature

    def _makeFeatures(self):
        """Create all mark-related features."""
        abvmGlyphs = self._getAbvmGlyphs()
        
        def include(glyphName):
            return glyphName in abvmGlyphs if abvmGlyphs else True
        
        features = []
        if not self.getFeature("mark"):
            features.append(self._makeMarkFeature(include))
        if not self.getFeature("mkmk"):
            features.append(self._makeMkmkFeature(include))
        if abvmGlyphs:
            if not self.getFeature("abvm"):
                features.append(self._makeAbvmOrBlwmFeature("abvm", include))
            if not self.getFeature("blwm"):
                features.append(self._makeAbvmOrBlwmFeature("blwm", include))
        return features

    def _getAbvmGlyphs(self):
        """Return glyphs that need abvm/blwm features."""
        abvmGlyphs = set()
        for glyphName in self.context.font.keys():
            if glyphName.startswith((".", "_")):
                continue
            glyph = self.context.font[glyphName]
            if glyph.unicode is not None:
                scripts = unicodeScriptExtensions(glyph.unicode)
                if scripts & self.scriptsUsingAbvm:
                    abvmGlyphs.add(glyphName)
        return abvmGlyphs or None

    def _write(self):
        """Generate and write the mark features."""
        anchors = self._getAnchorPairs()
        
        # Classify anchors into base, ligature and mark anchors
        for key, pairs in anchors.items():
            for glyphName, anchor in pairs:
                if anchor.isMark:
                    self.context.markGlyphs.add(glyphName)
                    self.context.markAnchors.setdefault(glyphName, []).append(anchor)
                elif anchor.number is not None:
                    self.context.ligaGlyphs.add(glyphName)
                    component = anchor.number - 1
                    while len(self.context.ligaAnchors.get(glyphName, [])) <= component:
                        self.context.ligaAnchors.setdefault(glyphName, []).append([])
                    self.context.ligaAnchors[glyphName][component].append(anchor)
                else:
                    self.context.baseGlyphs.add(glyphName)
                    self.context.baseAnchors.setdefault(glyphName, []).append(anchor)
        
        self._makeMarkClassDefinitions()
        self._pruneUnusedAnchors()
        self._setBaseAnchorMarkClasses()
        
        self._makeMarkToBaseAttachments()
        self._makeMarkToMarkAttachments()
        self._makeMarkToLigaAttachments()
        
        return self._makeFeatures()
