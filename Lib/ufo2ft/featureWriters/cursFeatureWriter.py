from fontTools.misc.fixedTools import otRound

from ufo2ft.featureWriters import BaseFeatureWriter, ast
from ufo2ft.util import classifyGlyphs, unicodeScriptDirection


class CursFeatureWriter(BaseFeatureWriter):
    """Generate a curs feature base on glyph anchors.

    The default mode is 'skip': i.e. if the 'curs' feature is already present in
    the feature file, it is not generated again.

    The optional 'append' mode will add extra lookups to an already existing
    features, if any.

    By default, anchors names 'entry' and 'exit' will be used to connect the
    'entry' anchor of a glyph with the 'exit' anchor of the preceding glyph.
    """
    tableTag = 'GPOS'
    features = frozenset(['curs'])

    def _makeCursiveFeature(self):
        """Create the cursive positioning feature."""
        feature = ast.FeatureBlock("curs")
        direction = unicodeScriptDirection(self.font.info.unicodeRanges)
        
        # Classify glyphs based on their anchors
        glyphs = classifyGlyphs(
            self.font,
            entryAnchorNames=["entry"],
            exitAnchorNames=["exit"]
        )
        
        if not glyphs:
            return None
            
        lookup = self._makeCursiveLookup(glyphs, direction)
        feature.statements.append(lookup)
        return feature

    def _makeCursiveLookup(self, glyphs, direction=None):
        """Create a lookup for cursive positioning."""
        lookup = ast.LookupBlock("cursive")
        statements = self._makeCursiveStatements(glyphs)
        lookup.statements.extend(statements)
        return lookup

    def _makeCursiveStatements(self, glyphs):
        """Create positioning statements for cursive attachment."""
        statements = []
        for glyphName, anchors in glyphs.items():
            entryAnchor = anchors.get("entry")
            exitAnchor = anchors.get("exit")
            
            if entryAnchor or exitAnchor:
                pos = ast.PositioningStatement(glyphName)
                
                if entryAnchor:
                    pos.entryAnchor = (
                        otRound(entryAnchor.x),
                        otRound(entryAnchor.y)
                    )
                
                if exitAnchor:
                    pos.exitAnchor = (
                        otRound(exitAnchor.x),
                        otRound(exitAnchor.y)
                    )
                
                statements.append(pos)
        
        return statements

    def _write(self):
        """Write the curs feature to the feature file."""
        if self.skipFeatureExists():
            return False
            
        feature = self._makeCursiveFeature()
        if feature is None:
            return False
            
        self.features.append(feature)
        return True
