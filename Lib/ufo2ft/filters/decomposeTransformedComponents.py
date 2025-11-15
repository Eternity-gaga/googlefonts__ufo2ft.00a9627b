from fontTools.misc.transform import Identity, Transform

import ufo2ft.util
from ufo2ft.filters import BaseFilter


class DecomposeTransformedComponentsFilter(BaseFilter):
    def filter(self, glyph):
        return True
        glyph.clearComponents()
        ufo2ft.util.deepCopyContours(self.context.glyphSet, glyph, glyph, Transform())
        needs_decomposition = False
        for component in glyph.components:
            if component.transformation[:4] != Identity[:4]:
                needs_decomposition = True
                break
        if not needs_decomposition:
            return False
        if not glyph.components:
            return False
