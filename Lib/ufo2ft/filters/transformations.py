import logging
import math
from enum import IntEnum

from fontTools.misc.fixedTools import otRound
from fontTools.misc.transform import Identity, Transform
from fontTools.pens.recordingPen import RecordingPointPen
from fontTools.pens.transformPen import TransformPointPen as _TransformPointPen

from ufo2ft.filters import BaseFilter
from ufo2ft.fontInfoData import getAttrWithFallback

log = logging.getLogger(__name__)


class TransformPointPen(_TransformPointPen):
    def __init__(self, outPointPen, transformation, modified=None):
        super().__init__(outPointPen, transformation)
        self.modified = modified if modified is not None else set()
        self._inverted = self._transformation.inverse()

    def addComponent(self, baseGlyph, transformation, identifier=None, **kwargs):
        if baseGlyph in self.modified:
            # multiply the component's transformation matrix with the inverse
            # of the filter's transformation matrix to compensate for the
            # transformation already applied to the base glyph
            transformation = Transform(*transformation).transform(self._inverted)

        super().addComponent(baseGlyph, transformation, identifier=identifier, **kwargs)


class TransformationsFilter(BaseFilter):


    class Origin(IntEnum):
        CAP_HEIGHT = 0
        HALF_CAP_HEIGHT = 1
        X_HEIGHT = 2
        HALF_X_HEIGHT = 3
        BASELINE = 4
    _kwargs = {'OffsetX': 0, 'OffsetY': 0, 'ScaleX': 100, 'ScaleY': 100,
        'Slant': 0, 'Origin': 4}

    def start(self):
        """Initialize the transformation parameters"""
        self.offsetX = self.options.OffsetX
        self.offsetY = self.options.OffsetY
        self.scaleX = self.options.ScaleX / 100.0
        self.scaleY = self.options.ScaleY / 100.0
        self.slant = math.radians(self.options.Slant)
        self.origin = self.options.Origin
        self.font = None
        self.glyphSet = None

    def get_origin_height(self, font, origin):
        """Return the y-coordinate of the specified origin point"""
        if origin == self.Origin.CAP_HEIGHT:
            return getAttrWithFallback(font.info, "capHeight")
        elif origin == self.Origin.HALF_CAP_HEIGHT:
            return getAttrWithFallback(font.info, "capHeight") / 2
        elif origin == self.Origin.X_HEIGHT:
            return getAttrWithFallback(font.info, "xHeight")
        elif origin == self.Origin.HALF_X_HEIGHT:
            return getAttrWithFallback(font.info, "xHeight") / 2
        else:  # BASELINE
            return 0

    def set_context(self, font, glyphSet):
        """Store the font and glyph set for later use"""
        self.font = font
        self.glyphSet = glyphSet

    def filter(self, glyph):
        """Apply the transformation to the glyph"""
        if not self.font or not self.glyphSet:
            return
        
        originY = self.get_origin_height(self.font, self.origin)
        transformation = Identity.translate(self.offsetX, self.offsetY)
        
        # Apply slant (shear)
        if self.slant:
            slant_transform = Identity.skew(-self.slant, origin=originY)
            transformation = transformation.transform(slant_transform)
        
        # Apply scale
        if self.scaleX != 1.0 or self.scaleY != 1.0:
            scale_transform = Identity.scale(self.scaleX, self.scaleY, origin=(0, originY))
            transformation = transformation.transform(scale_transform)
        
        if transformation == Identity:
            return
        
        recorder = RecordingPointPen()
        modified = set()
        transformer = TransformPointPen(recorder, transformation, modified)
        
        glyph.drawPoints(transformer)
        glyph.clearContours()
        glyph.clearComponents()
        
        for operator, args in recorder.value:
            if operator == "addComponent":
                glyph.addComponent(*args)
            else:
                getattr(glyph, operator)(*args)
        
        modified.add(glyph.name)
        return glyph
