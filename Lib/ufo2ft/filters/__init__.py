import importlib
import logging
from inspect import getfullargspec, isclass

from ufo2ft.constants import FILTERS_KEY
from ufo2ft.util import _loadPluginFromString

from .base import BaseFilter
from .cubicToQuadratic import CubicToQuadraticFilter
from .decomposeComponents import DecomposeComponentsFilter
from .decomposeTransformedComponents import DecomposeTransformedComponentsFilter
from .dottedCircle import DottedCircleFilter
from .explodeColorLayerGlyphs import ExplodeColorLayerGlyphsFilter
from .flattenComponents import FlattenComponentsFilter
from .propagateAnchors import PropagateAnchorsFilter
from .removeOverlaps import RemoveOverlapsFilter
from .sortContours import SortContoursFilter
from .transformations import TransformationsFilter

__all__ = [
    "BaseFilter",
    "CubicToQuadraticFilter",
    "DecomposeComponentsFilter",
    "DecomposeTransformedComponentsFilter",
    "DottedCircleFilter",
    "ExplodeColorLayerGlyphsFilter",
    "FlattenComponentsFilter",
    "PropagateAnchorsFilter",
    "RemoveOverlapsFilter",
    "SortContoursFilter",
    "TransformationsFilter",
    "loadFilters",
    "loadFilterFromString",
]


logger = logging.getLogger(__name__)


def getFilterClass(filterName, pkg="ufo2ft.filters"):
    """Given a filter name, import and return the filter class.
    By default, filter modules are searched within the ``ufo2ft.filters``
    package.
    """
    # TODO add support for third-party plugin discovery?
    # if filter name is 'Foo Bar', the module should be called 'fooBar'
    filterName = filterName.replace(" ", "")
    moduleName = filterName[0].lower() + filterName[1:]
    module = importlib.import_module(".".join([pkg, moduleName]))
    # if filter name is 'Foo Bar', the class should be called 'FooBarFilter'
    className = filterName[0].upper() + filterName[1:]
    if not className.endswith("Filter"):
        className += "Filter"
    return getattr(module, className)


def loadFilters(ufo):
    """Parse custom filters from the ufo's lib.plist. Return two lists,
    one for the filters that are applied before decomposition of composite
    glyphs, another for the filters that are applied after decomposition.
    """
    pre_filters = []
    post_filters = []
    
    if FILTERS_KEY not in ufo.lib:
        return pre_filters, post_filters
        
    filter_specs = ufo.lib[FILTERS_KEY]
    if not isinstance(filter_specs, list):
        logger.warning(f"Expected list of filters, got {type(filter_specs)}")
        return pre_filters, post_filters
        
    for spec in filter_specs:
        if isinstance(spec, str):
            # Default to post-decomposition for backward compatibility
            post_filters.append(loadFilterFromString(spec))
        elif isinstance(spec, dict):
            try:
                filter_obj = loadFilterFromString(spec["name"])
                if spec.get("pre", False):
                    pre_filters.append(filter_obj)
                else:
                    post_filters.append(filter_obj)
            except (KeyError, ValueError, TypeError, ImportError) as e:
                logger.warning(f"Failed to load filter {spec}: {e}")
        else:
            logger.warning(f"Ignoring invalid filter specification: {spec}")
            
    return pre_filters, post_filters


def isValidFilter(klass):
    """Return True if 'klass' is a valid filter class.
    A valid filter class is a class (of type 'type'), that has
    a '__call__' (bound method), with the signature matching the same method
    from the BaseFilter class:

           def __call__(self, font, glyphSet=None)
    """
    if not isclass(klass):
        return False
    
    call_method = getattr(klass, '__call__', None)
    if call_method is None:
        return False
    
    argspec = getfullargspec(call_method)
    # Check args match: ['self', 'font', 'glyphSet']
    if len(argspec.args) != 3:
        return False
    if argspec.args[0] != 'self' or argspec.args[1] != 'font' or argspec.args[2] != 'glyphSet':
        return False
    # Check default for glyphSet is None
    if argspec.defaults is None or len(argspec.defaults) != 1 or argspec.defaults[0] is not None:
        return False
    
    return True


def loadFilterFromString(spec):
    """Take a string specifying a filter class to load (either a built-in
    filter or one defined in an external, user-defined module), initialize it
    with given options and return the filter object.

    The string must conform to the following notation:
    - an optional python module, followed by '::'
    - a required class name; the class must have a method called 'filter'
      with the same signature as the BaseFilter.
    - an optional list of keyword-only arguments enclosed by parentheses

    Raises ValueError if the string doesn't conform to this specification;
    TypeError if imported name is not a filter class; and ImportError if the
    user-defined module cannot be imported.

    Examples:

    >>> loadFilterFromString("ufo2ft.filters.removeOverlaps::RemoveOverlapsFilter")
    <ufo2ft.filters.removeOverlaps.RemoveOverlapsFilter object at ...>
    """
    return _loadPluginFromString(spec, "ufo2ft.filters", isValidFilter)
