import logging

from fontTools.misc.transform import Transform

from ufo2ft.filters import BaseFilter

logger = logging.getLogger(__name__)


class FlattenComponentsFilter(BaseFilter):

    def __call__(self, font, glyphSet=None):
        """Flatten nested components in all glyphs of the font.
        
        Args:
            font: The font to process.
            glyphSet: Optional subset of glyphs to process. If None, processes all glyphs.
        
        Returns:
            bool: True if any glyphs were modified, False otherwise.
        """
        if glyphSet is None:
            glyphSet = font
        modified = False
        for glyph in glyphSet.values():
            modified |= self.filter(glyph)
        return modified

    def filter(self, glyph):
        """Flatten nested components in a single glyph.
        
        Args:
            glyph: The glyph to process.
        
        Returns:
            bool: True if the glyph was modified, False otherwise.
        """
        if not glyph.components:
            return False
            
        new_components = []
        modified = False
        for component in glyph.components:
            flattened = _flattenComponent(glyph.font, component, glyph)
            if len(flattened) == 1 and flattened[0][0] == component.baseGlyph:
                # Component wasn't flattened, keep original
                new_components.append(component)
            else:
                # Component was flattened, add all flattened components
                for name, transformation in flattened:
                    new_component = type(component)()
                    new_component.baseGlyph = name
                    new_component.transformation = transformation.toTuple()
                    new_components.append(new_component)
                modified = True
        
        if modified:
            glyph.components = new_components
        
        return modified


def _flattenComponent(glyphSet, component, found_in):
    """Returns a list of tuples (baseGlyph, transform) of nested component."""
    if component.baseGlyph not in glyphSet:
        raise ValueError(
            f"Could not find component '{component.baseGlyph}' used in '{found_in.name}'"
        )

    glyph = glyphSet[component.baseGlyph]
    # Any contour will cause components to be decomposed
    if not glyph.components or len(glyph) > 0:
        transformation = Transform(*component.transformation)
        return [(component.baseGlyph, transformation)]

    all_flattened_components = []
    for nested in glyph.components:
        flattened_components = _flattenComponent(glyphSet, nested, found_in=glyph)
        for i, (name, tr) in enumerate(flattened_components):
            flat_tr = Transform(*component.transformation)
            flat_tr = flat_tr.translate(tr.dx, tr.dy)
            flat_tr = flat_tr.transform((tr.xx, tr.xy, tr.yx, tr.yy, 0, 0))
            flattened_components[i] = (name, flat_tr)
        all_flattened_components.extend(flattened_components)
    return all_flattened_components
