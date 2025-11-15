import logging

from cu2qu.pens import Cu2QuPointPen
from cu2qu.ufo import CURVE_TYPE_LIB_KEY, DEFAULT_MAX_ERR

from ufo2ft.filters import BaseFilter
from ufo2ft.fontInfoData import getAttrWithFallback

logger = logging.getLogger(__name__)


class CubicToQuadraticFilter(BaseFilter):
    _kwargs = {
        "conversionError": None,
        "reverseDirection": True,
        "rememberCurveType": False,
    }

    def set_context(self, font, glyphSet):
        ctx = super().set_context(font, glyphSet)

        relativeError = self.options.conversionError or DEFAULT_MAX_ERR
        ctx.absoluteError = relativeError * getAttrWithFallback(font.info, "unitsPerEm")

        ctx.stats = {}

        return ctx

    def __call__(self, font, glyphSet=None):
        """Convert cubic Bezier curves to quadratic curves in all glyphs."""
        self.set_context(font, glyphSet or font)
    
        modified = False
        for glyph in self.context.glyphSet:
            if self.filter(glyph):
                modified = True
                if self.options.rememberCurveType:
                    lib = glyph.lib
                    if CURVE_TYPE_LIB_KEY not in lib:
                        lib[CURVE_TYPE_LIB_KEY] = "quadratic"
    
        if self.context.stats:
            logger.info(
                "New spline lengths: %s",
                ", ".join(
                    f"{k}: {v}" for k, v in sorted(self.context.stats.items())
                )
            )
    
        return modified

    def filter(self, glyph):
        if not len(glyph):
            return False

        pen = Cu2QuPointPen(
            glyph.getPointPen(),
            self.context.absoluteError,
            reverse_direction=self.options.reverseDirection,
            stats=self.context.stats,
        )
        contours = list(glyph)
        glyph.clearContours()
        for contour in contours:
            contour.drawPoints(pen)
        return True
