import logging
from collections import OrderedDict, namedtuple
from types import SimpleNamespace

from ufo2ft.constants import OPENTYPE_CATEGORIES_KEY
from ufo2ft.errors import InvalidFeaturesData
from ufo2ft.featureWriters import ast
from ufo2ft.util import unicodeScriptExtensions

INSERT_FEATURE_MARKER = r"\s*# Automatic Code.*"


class BaseFeatureWriter:
    """Abstract features writer.

    The `tableTag` class attribute (str) states the tag of the OpenType
    Layout table which the generated features are intended for.
    For example: "GPOS", "GSUB", "BASE", etc.

    The `features` class attribute defines the set of all the features
    that this writer supports. If you want to only write some of the
    available features you can provide a smaller sequence to 'features'
    constructor argument. By the default all the features supported by
    this writer will be outputted.

    Two writing modes are defined here:
    1) "skip" (default) will not write features if already present;
    2) "append" will add additional lookups to an existing feature,
       if present, or it will add a new one at the end of all features.
    Subclasses can set a different default mode or define a different
    set of `_SUPPORTED_MODES`.

    The `options` class attribute contains a mapping of option
    names with their default values. These can be overridden on an
    instance by passing keyword arguments to the constructor.
    """
    tableTag = None
    features = frozenset()
    mode = 'skip'
    insertFeatureMarker = INSERT_FEATURE_MARKER
    options = {}
    _SUPPORTED_MODES = frozenset(['skip', 'append'])

    def __init__(self, features=None, mode=None, **kwargs):
        if features is not None:
            self.features = frozenset(features)
        if mode is not None:
            if mode not in self._SUPPORTED_MODES:
                raise ValueError(f"Unsupported mode: {mode!r}")
            self.mode = mode
        self.context = None
        self.options = dict(self.options)
        self.options.update(kwargs)

    def setContext(self, font, feaFile, compiler=None):
        self.context = SimpleNamespace()
        self.context.font = font
        self.context.feaFile = feaFile
        self.context.compiler = compiler
        
        if self.mode == 'skip':
            existing = {f.name for f in feaFile.features if f.name in self.features}
            self.context.features = self.features - existing
        else:
            self.context.features = self.features
            
        return self.context

    def shouldContinue(self):
        return bool(self.context.features)

    def write(self, font, feaFile, compiler=None):
        self.setContext(font, feaFile, compiler)
        if not self.shouldContinue():
            return False
        try:
            return self._write()
        finally:
            self.context = None

    def _write(self):
        raise NotImplementedError

    def _insert(self, feaFile, classDefs=None, anchorDefs=None,
        markClassDefs=None, lookups=None, features=None):
        markers = self.collectInsertMarkers(
            feaFile, self.insertFeatureMarker, features or self.context.features)
        
        for feature, (block, comment) in markers.items():
            if classDefs:
                feaFile.classDefinitions.update(classDefs)
            if markClassDefs:
                feaFile.markClasses.update(markClassDefs)
            if anchorDefs:
                feaFile.anchors.update(anchorDefs)
            if lookups:
                for lookup in lookups:
                    feaFile.addLookup(lookup)
            if features:
                for feature in features:
                    feaFile.addFeature(feature, block=block, after=comment)

    @staticmethod
    def collectInsertMarkers(feaFile, insertFeatureMarker, featureTags):
        markers = {}
        for feature in featureTags:
            for block in feaFile.featureBlocks:
                for i, statement in enumerate(block.statements):
                    if (isinstance(statement, ast.Comment) and 
                        insertFeatureMarker.match(statement.text)):
                        markers[feature] = (block, statement)
                        break
        return markers

    def makeUnicodeToGlyphNameMapping(self):
        cmap = self.context.font.getCharacterMapping()
        return {uv: g[0] for uv, g in cmap.items() if g}

    def getOrderedGlyphSet(self):
        font = self.context.font
        glyphOrder = font.glyphOrder
        return OrderedDict((name, font[name]) for name in glyphOrder if name in font)

    def compileGSUB(self):
        if not self.context.compiler:
            return None
        return self.context.compiler.compileGSUB()

    def getOpenTypeCategories(self):
        categories = self.context.font.lib.get(OPENTYPE_CATEGORIES_KEY, {})
        unassigned = set()
        bases = set()
        ligatures = set()
        marks = set()
        components = set()
        
        for gname, cat in categories.items():
            if cat == 'base':
                bases.add(gname)
            elif cat == 'ligature':
                ligatures.add(gname)
            elif cat == 'mark':
                marks.add(gname)
            elif cat == 'component':
                components.add(gname)
            else:
                unassigned.add(gname)
                
        return (unassigned, bases, ligatures, marks, components)

    def getGDEFGlyphClasses(self):
        gdef = getattr(self.context.feaFile, 'tableGDEF', None)
        if not gdef:
            return (None, None, None, None)
            
        return (
            set(gdef.glyphClassDef.baseGlyphs) if gdef.glyphClassDef else None,
            set(gdef.glyphClassDef.ligatureGlyphs) if gdef.glyphClassDef else None,
            set(gdef.glyphClassDef.markGlyphs) if gdef.glyphClassDef else None,
            set(gdef.glyphClassDef.componentGlyphs) if gdef.glyphClassDef else None
        )

    def guessFontScripts(self):
        scripts = set()
        cmap = self.context.font.getCharacterMapping()
        
        for uv in cmap:
            ext = unicodeScriptExtensions(uv)
            if len(ext) == 1:
                scripts.update(ext)
                
        for ls in getattr(self.context.feaFile, 'languagesystems', []):
            if ls.script:
                scripts.add(ls.script)
                
        return scripts
