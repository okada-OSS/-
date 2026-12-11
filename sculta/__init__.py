"""Sculta — 1行の式で立体をつくり、STL・3MF・GLB・STEP に書き出す。

    from sculta import box
    box(40, 30, 20).fillet(3).shell(2, open="top").cut(z=5).export("cup.stl")
"""

from .export import FORMATS, export, triangulate
from .primitives import box, cone, cylinder, sphere, torus
from .shape import ScultaError, Shape

__version__ = "0.1.0"
__all__ = [
    "Shape", "ScultaError",
    "box", "cylinder", "sphere", "cone", "torus",
    "export", "triangulate", "FORMATS",
]
