from ufo2ft.constants import COLOR_LAYER_MAPPING_KEY, COLOR_LAYERS_KEY
from ufo2ft.filters import BaseFilter
from ufo2ft.util import _GlyphSet


class ExplodeColorLayerGlyphsFilter(BaseFilter):
    """This filter doesn't really filter glyphs, but copies glyphs
    from UFO layers to alternate glyphs in the default layer, for use
    in the COLR table.
    """

    def set_context(self, font, glyphSet):
        """Store references to the font and glyphSet for later use."""
        self.font = font
        self.glyphSet = glyphSet

    def _getLayer(self, font, layerName):
        """Get a glyph set for the specified layer, or None if it doesn't exist."""
        if layerName not in font.layers:
            return None
        return font.layers[layerName]

    def _copyGlyph(self, layerGlyphSet, glyphSet, glyphName, layerName):
        """Copy a glyph from a layer to the default glyph set with a new name."""
        newName = f"{glyphName}.{layerName}"
        if newName in glyphSet:
            return newName
        
        if glyphName not in layerGlyphSet:
            return None
            
        glyph = layerGlyphSet[glyphName]
        newGlyph = glyph.copy()
        glyphSet[newName] = newGlyph
        return newName

    def filter(self, glyph):
        """Process each glyph to handle color layer mappings."""
        if not hasattr(self, 'font') or not hasattr(self, 'glyphSet'):
            return False
            
        lib = self.font.lib
        if COLOR_LAYER_MAPPING_KEY not in lib:
            return False
            
        colorLayerMapping = lib[COLOR_LAYER_MAPPING_KEY]
        glyphName = glyph.name
        
        if glyphName not in colorLayerMapping:
            return False
            
        layerNames = colorLayerMapping[glyphName]
        if not layerNames:
            return False
            
        for layerName in layerNames:
            layerGlyphSet = self._getLayer(self.font, layerName)
            if layerGlyphSet is None:
                continue
                
            self._copyGlyph(layerGlyphSet, self.glyphSet, glyphName, layerName)
            
        return False
