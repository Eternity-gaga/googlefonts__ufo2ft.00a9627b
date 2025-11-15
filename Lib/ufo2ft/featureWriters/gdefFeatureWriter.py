from ufo2ft.featureWriters import BaseFeatureWriter, ast


class GdefFeatureWriter(BaseFeatureWriter):
    """Generates a GDEF table based on OpenType Category and glyph anchors.

    It skips generating the GDEF if a GDEF is defined in the features.

    It uses the 'public.openTypeCategories' values to create the GDEF ClassDefs
    and the ligature caret anchors to create the GDEF ligature carets.

    """
    tableTag = 'GDEF'
    features = frozenset(['GlyphClassDefs', 'LigatureCarets'])
    insertFeatureMarker = None

    def setContext(self, font, feaFile, compiler=None):
        """Store the font, feature file and compiler objects for later use."""
        self.font = font
        self.feaFile = feaFile
        self.compiler = compiler

    def _getLigatureCarets(self):
        """Return a dict mapping ligature glyph names to their caret positions."""
        carets = {}
        for glyph in self.font:
            if not glyph.anchors:
                continue
            caret_anchors = sorted(
                (a for a in glyph.anchors if a.name.startswith('caret_')),
                key=lambda a: int(a.name[6:]) if a.name[6:].isdigit() else 0
            )
            if caret_anchors:
                carets[glyph.name] = [a.x for a in caret_anchors]
        return carets

    def _sortedGlyphClass(self, glyphNames):
        """Return glyph names sorted alphabetically for consistent output."""
        return sorted(glyphNames, key=lambda n: n.lower())

    def _write(self):
        """Generate GDEF table content if not already defined in features."""
        if self.feaFile and self.feaFile.hasTable(self.tableTag):
            return None

        statements = []
        classDefs = {}
        carets = self._getLigatureCarets()

        # Process glyph classes
        for glyph in self.font:
            category = glyph.lib.get('public.openTypeCategory')
            if category:
                classDefs.setdefault(category, []).append(glyph.name)

        # Generate GlyphClassDef statements
        if classDefs:
            baseGlyphs = self._sortedGlyphClass(classDefs.get('base', []))
            ligatureGlyphs = self._sortedGlyphClass(classDefs.get('ligature', []))
            markGlyphs = self._sortedGlyphClass(classDefs.get('mark', []))
            componentGlyphs = self._sortedGlyphClass(classDefs.get('component', []))

            statements.append(
                ast.GlyphClassDefStatement(
                    baseGlyphs, ligatureGlyphs, markGlyphs, componentGlyphs
                )
            )

        # Generate LigatureCaretByPos statements
        for glyphName in self._sortedGlyphClass(carets.keys()):
            statements.append(
                ast.LigatureCaretByPosStatement(glyphName, carets[glyphName])
            )

        if statements:
            return ast.FeatureFile(statements=statements)
        return None
