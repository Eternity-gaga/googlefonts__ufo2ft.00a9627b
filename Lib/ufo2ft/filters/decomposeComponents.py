from fontTools.misc.transform import Transform

import ufo2ft.util
from ufo2ft.filters import BaseFilter


class DecomposeComponentsFilter(BaseFilter):
    def filter(self, glyph):
        """Decompose all components in the glyph into outline data."""
        if not glyph.components:
            return False
    
        for component in glyph.components:
            base_glyph = self.glyphSet[component.baseGlyph]
            transformation = Transform(*component.transformation)
            for contour in base_glyph:
                new_contour = contour.transform(transformation)
                glyph.appendContour(new_contour)
    
        glyph.clearComponents()
        return True
