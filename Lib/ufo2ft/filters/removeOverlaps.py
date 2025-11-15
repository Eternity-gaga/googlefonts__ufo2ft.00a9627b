import logging
from enum import Enum

from ufo2ft.filters import BaseFilter

logger = logging.getLogger(__name__)


class RemoveOverlapsFilter(BaseFilter):


    class Backend(Enum):
        BOOLEAN_OPERATIONS = 'booleanOperations'
        SKIA_PATHOPS = 'pathops'
    _kwargs = {'backend': Backend.BOOLEAN_OPERATIONS}

    def start(self):
        """Initialize the filter based on the selected backend."""
        backend = self.options.backend
        if backend == self.Backend.BOOLEAN_OPERATIONS:
            try:
                import booleanOperations
                self.backend = 'booleanOperations'
            except ImportError:
                logger.error(
                    "booleanOperations not available, falling back to pathops"
                )
                self.backend = 'pathops'
        else:
            self.backend = 'pathops'

    def filter(self, glyph):
        """Remove path overlaps in the given glyph using the selected backend."""
        if not glyph or not len(glyph):
            return False
        
        if self.backend == 'booleanOperations':
            from booleanOperations import union
            contours = []
            for contour in glyph:
                contours.append(contour)
            if not contours:
                return False
            union(contours, glyph.getPointPen())
        else:
            from pathops import union
            from fontTools.pens.recordingPen import RecordingPen
            from fontTools.pens.pointPen import PointToSegmentPen
            
            pen = RecordingPen()
            pointPen = PointToSegmentPen(pen)
            for contour in glyph:
                contour.drawPoints(pointPen)
            path = pen.getCommands()
            
            pathops_path = union([path])
            
            glyph.clearContours()
            pathops_path.draw(glyph.getPen())
        
        return True
