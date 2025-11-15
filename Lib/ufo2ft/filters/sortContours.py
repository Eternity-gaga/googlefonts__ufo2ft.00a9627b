import logging

import fontTools.pens.boundsPen

from ufo2ft.filters import BaseFilter

logger = logging.getLogger(__name__)


class SortContoursFilter(BaseFilter):
    """Sort contours by their bounding box.

    ATTENTION: This filter should be run after decomposition! Mixed contours and
    components cannot meaningfully be sorted.

    This is to work around the undefined contour order in pyclipper, see
    https://sourceforge.net/p/polyclipping/bugs/195/. It only strikes on glyphs
    that contain a lot of contours on the same height (think word marks or glyphs
    like U+FFFC OBJECT REPLACEMENT CHARACTER, U+034F COMBINING GRAPHEME JOINER
    or U+2591 LIGHT SHADE).
    """

    def filter(self, glyph):
        """Sort contours by their bounding box coordinates."""
        if not len(glyph):
            return False
        
        # Get contours and their bounding boxes
        contours = []
        for contour in glyph:
            bounds = _control_bounding_box(contour)
            if bounds is None:  # empty contour
                continue
            contours.append((bounds, contour))
        
        if not contours:
            return False
        
        # Sort by (y1, x1, y2, x2) to ensure consistent ordering
        contours.sort(key=lambda item: (
            -item[0][1],  # top (negative for descending sort)
            item[0][0],    # left
            -item[0][3],   # bottom (negative for descending sort)
            item[0][2]     # right
        ))
        
        # Clear and rebuild glyph with sorted contours
        glyph.clearContours()
        for _, contour in contours:
            glyph.appendContour(contour)
        
        return True


def _control_bounding_box(contour):
    pen = fontTools.pens.boundsPen.ControlBoundsPen(None)
    p2s_pen = fontTools.pens.pointPen.PointToSegmentPen(pen)
    contour.drawPoints(p2s_pen)
    return pen.bounds
