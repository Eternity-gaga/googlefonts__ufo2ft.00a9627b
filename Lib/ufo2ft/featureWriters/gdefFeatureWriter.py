from ufo2ft.featureWriters import BaseFeatureWriter, ast


class GdefFeatureWriter(BaseFeatureWriter):
    """Generates a GDEF table based on OpenType Category and glyph anchors.

    It skips generating the GDEF if a GDEF is defined in the features.

    It uses the 'public.openTypeCategories' values to create the GDEF ClassDefs
    and the ligature caret anchors to create the GDEF ligature carets.

    """

    tableTag = "GDEF"
    features = frozenset(["GlyphClassDefs", "LigatureCarets"])
    insertFeatureMarker = None

    def setContext(self, font, feaFile, compiler=None):
        ctx = super().setContext(font, feaFile, compiler=compiler)

        ctx.gdefTableBlock = ast.findTable(self.context.feaFile, "GDEF")
        if ctx.gdefTableBlock:
            for fea in ctx.gdefTableBlock.statements:
                if isinstance(fea, ast.GlyphClassDefStatement):
                    ctx.todo.discard("GlyphClassDefs")
                elif isinstance(fea, ast.LigatureCaretByIndexStatement) or isinstance(
                    fea, ast.LigatureCaretByPosStatement
                ):
                    ctx.todo.discard("LigatureCarets")

                if not ctx.todo:
                    break

        ctx.orderedGlyphSet = self.getOrderedGlyphSet()

        if "GlyphClassDefs" in ctx.todo:
            ctx.openTypeCategories = self.getOpenTypeCategories()
            if not any(ctx.openTypeCategories):
                ctx.todo.remove("GlyphClassDefs")
        if "LigatureCarets" in ctx.todo:
            ctx.ligatureCarets = self._getLigatureCarets()
            if not ctx.ligatureCarets:
                ctx.todo.remove("LigatureCarets")

        return ctx

    def _getLigatureCarets(self):
        """Return a dictionary mapping glyph names to lists of caret positions.
    
        The positions are extracted from ligature caret anchors in the glyph data.
        """
        carets = {}
        for glyph in self.context.orderedGlyphSet:
            glyph_obj = self.context.font[glyph]
            if not hasattr(glyph_obj, 'anchors'):
                continue
            
            caret_positions = []
            # Collect all caret anchors and sort them by name
            caret_anchors = sorted(
                (a for a in glyph_obj.anchors if a.name and a.name.startswith('caret_')),
                key=lambda a: a.name
            )
        
            for anchor in caret_anchors:
                if anchor.x is not None:  # Only consider x coordinate
                    caret_positions.append(anchor.x)
        
            if caret_positions:
                carets[glyph] = caret_positions
    
        return carets

    def _sortedGlyphClass(self, glyphNames):
        return sorted(n for n in self.context.orderedGlyphSet if n in glyphNames)

    def _write(self):
        feaFile = self.context.feaFile
        gdefTableBlock = self.context.gdefTableBlock
        if not gdefTableBlock:
            gdefTableBlock = ast.TableBlock("GDEF")
            feaFile.statements.append(gdefTableBlock)

        if "GlyphClassDefs" in self.context.todo:
            categories = self.context.openTypeCategories
            glyphClassDefs = ast.GlyphClassDefStatement(
                ast.GlyphClass(self._sortedGlyphClass(categories.base)),
                ast.GlyphClass(self._sortedGlyphClass(categories.mark)),
                ast.GlyphClass(self._sortedGlyphClass(categories.ligature)),
                ast.GlyphClass(self._sortedGlyphClass(categories.component)),
            )
            gdefTableBlock.statements.append(glyphClassDefs)

        if "LigatureCarets" in self.context.todo:
            ligatureCarets = [
                ast.LigatureCaretByPosStatement(ast.GlyphName(glyphName), carets)
                for glyphName, carets in self.context.ligatureCarets.items()
            ]
            gdefTableBlock.statements.extend(ligatureCarets)

        return True
