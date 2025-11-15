import logging

from cu2qu.pens import Cu2QuPointPen
from cu2qu.ufo import CURVE_TYPE_LIB_KEY, DEFAULT_MAX_ERR

from ufo2ft.filters import BaseFilter
from ufo2ft.fontInfoData import getAttrWithFallback

logger = logging.getLogger(__name__)


class CubicToQuadraticFilter(BaseFilter):
    _kwargs = {'conversionError': None, 'reverseDirection': True,
        'rememberCurveType': False}

    def set_context(self, font, glyphSet):
        """Store the font and glyphSet for later use."""
        self.font = font
        self.glyphSet = glyphSet

    def __call__(self, font, glyphSet=None):
        """Convert all cubic curves in the font to quadratic curves."""
        self.set_context(font, glyphSet or font)
        
        conversionError = self.options.conversionError or DEFAULT_MAX_ERR
        rememberCurveType = self.options.rememberCurveType
        
        if rememberCurveType:
            curveTypeLib = font.lib.setdefault(CURVE_TYPE_LIB_KEY, {})
        
        for glyph in font:
            if len(glyph) == 0:
                continue
            self.filter(glyph)
            if rememberCurveType:
                curveTypeLib[glyph.name] = "quadratic"
        
        return font

    def filter(self, glyph):
        """Convert cubic curves in the glyph to quadratic curves."""
        if len(glyph) == 0:
            return
        
        conversionError = self.options.conversionError or DEFAULT_MAX_ERR
        reverseDirection = self.options.reverseDirection
        
        from fontTools.pens.recordingPen import RecordingPen
        recorder = RecordingPen()
        glyph.draw(recorder)
        
        pointPen = Cu2QuPointPen(
            glyph.getPointPen(),
            max_err=conversionError,
            reverse_direction=reverseDirection
        )
        
        glyph.clearContours()
        recorder.replay(pointPen)
