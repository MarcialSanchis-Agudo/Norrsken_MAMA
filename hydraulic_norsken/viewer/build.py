"""Inline twin_solver.js into template.html -> twin_explorer.html (one self-contained page)."""
import os
d = os.path.dirname(os.path.abspath(__file__))
t = open(os.path.join(d, "template.html"), encoding="utf-8").read()
s = open(os.path.join(d, "twin_solver.js"), encoding="utf-8").read()
open(os.path.join(d, "twin_explorer.html"), "w", encoding="utf-8").write(t.replace("/*__SOLVER__*/", s))
print("wrote twin_explorer.html")
