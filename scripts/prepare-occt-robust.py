#!/usr/bin/env python3
"""Harden the OCCT source tree for FerroCAD's kernel boundary.

Three upstream defects are patched, each with an `occt-robust: <tag>` comment and
the same idempotent-edit discipline as `prepare-occt-wasi.py`:

1. `TopoDS_Shape`'s inline accessors dereference `myTShape` without a null
   check. The CDL comments promise `Standard_NullObject`, but OCCT 8.0.2 dropped
   the guard, so a null shape faults inside `ShapeType()` (~17 accessors). The
   guard only has an effect in a build without `No_Exception`; `occt-dist` now
   passes `-DBUILD_RELEASE_DISABLE_EXCEPTIONS=OFF` for exactly that reason.

2. `BRepOffset_MakeOffset::SelectShells()` reassigns `myOffsetShape` from
   `Deboucle3D()`, which returns a null shape when every shell collapses.
   `MakeSolid()` then early-returns without setting `myError`, and
   `MakeThickSolid()` still reports done -- so `BRepOffsetAPI_MakeThickSolid`
   hands back a null result with `IsDone() == true` (ferrocad/ferrocad#57,
   #82). Set the error and leave `myDone` false instead.

3. `BOPTools_AlgoTools::IsInternalFace()` trusts the angle method. Two shapes
   that only touch (e.g. tangent tori) can share a seam edge, and the method
   then picks the external face itself as the face "off" the solid, reporting
   it as internal. Corroborate an angle-based IN with the solid classifier;
   `OUT` is external, while `ON` (a face lying on the boundary) stays internal.

Usage::

    python3 scripts/prepare-occt-robust.py SRC
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Edit:
    path: str
    tag: str
    old: str
    new: str


SHAPE = "src/ModelingData/TKBRep/TopoDS/TopoDS_Shape.hxx"
OFFSET = "src/ModelingAlgorithms/TKOffset/BRepOffset/BRepOffset_MakeOffset.cxx"
BOPTOOLS = "src/ModelingAlgorithms/TKBO/BOPTools/BOPTools_AlgoTools.cxx"


def tag_of(name: str) -> str:
    return f"occt-robust: {name}"


def guarded(signature: str, name: str, message: str, body: str) -> str:
    return (
        f"  {signature}\n"
        "  {\n"
        f"    // {tag_of(name)}\n"
        f'    Standard_NullObject_Raise_if(myTShape.IsNull(), "{message}");\n'
        f"    {body}\n"
        "  }"
    )


# Every inline accessor that dereferences `myTShape`. `NbChildren()` already
# guards; `TShape()` only returns the handle; the comparison helpers use the
# handle directly, so none of them need an edit.
ACCESSORS = (
    ("ShapeType()", "TopAbs_ShapeEnum ShapeType() const", "TopoDS_Shape::ShapeType()", "return myTShape->ShapeType();"),
    ("Free()", "bool Free() const", "TopoDS_Shape::Free()", "return myTShape->Free();"),
    ("Free(bool)", "void Free(bool theIsFree)", "TopoDS_Shape::Free(bool)", "myTShape->Free(theIsFree);"),
    ("Locked()", "bool Locked() const", "TopoDS_Shape::Locked()", "return myTShape->Locked();"),
    ("Locked(bool)", "void Locked(bool theIsLocked)", "TopoDS_Shape::Locked(bool)", "myTShape->Locked(theIsLocked);"),
    ("Modified()", "bool Modified() const", "TopoDS_Shape::Modified()", "return myTShape->Modified();"),
    (
        "Modified(bool)",
        "void Modified(bool theIsModified)",
        "TopoDS_Shape::Modified(bool)",
        "myTShape->Modified(theIsModified);",
    ),
    ("Checked()", "bool Checked() const", "TopoDS_Shape::Checked()", "return myTShape->Checked();"),
    ("Checked(bool)", "void Checked(bool theIsChecked)", "TopoDS_Shape::Checked(bool)", "myTShape->Checked(theIsChecked);"),
    ("Orientable()", "bool Orientable() const", "TopoDS_Shape::Orientable()", "return myTShape->Orientable();"),
    (
        "Orientable(bool)",
        "void Orientable(const bool theIsOrientable)",
        "TopoDS_Shape::Orientable(bool)",
        "myTShape->Orientable(theIsOrientable);",
    ),
    ("Closed()", "bool Closed() const", "TopoDS_Shape::Closed()", "return myTShape->Closed();"),
    ("Closed(bool)", "void Closed(bool theIsClosed)", "TopoDS_Shape::Closed(bool)", "myTShape->Closed(theIsClosed);"),
    ("Infinite()", "bool Infinite() const", "TopoDS_Shape::Infinite()", "return myTShape->Infinite();"),
    (
        "Infinite(bool)",
        "void Infinite(bool theIsInfinite)",
        "TopoDS_Shape::Infinite(bool)",
        "myTShape->Infinite(theIsInfinite);",
    ),
    ("Convex()", "bool Convex() const", "TopoDS_Shape::Convex()", "return myTShape->Convex();"),
    ("Convex(bool)", "void Convex(bool theIsConvex)", "TopoDS_Shape::Convex(bool)", "myTShape->Convex(theIsConvex);"),
    ("EmptyCopy()", "void EmptyCopy()", "TopoDS_Shape::EmptyCopy()", "myTShape = myTShape->EmptyCopy();"),
)

EDITS: list[Edit] = [
    Edit(
        SHAPE,
        "include-null-object",
        "#include <Standard_Handle.hxx>\n#include <TopLoc_Location.hxx>",
        "#include <Standard_Handle.hxx>\n"
        "#include <Standard_NullObject.hxx>\n"
        "#include <TopLoc_Location.hxx> // " + tag_of("include-null-object"),
    ),
]

for name, signature, message, body in ACCESSORS:
    EDITS.append(
        Edit(
            SHAPE,
            "guard-" + name,
            f"  {signature} {{ {body} }}",
            guarded(signature, "guard-" + name, message, body),
        )
    )

EDITS += [
    Edit(
        OFFSET,
        "select-shells-null",
        "  SelectShells();\n",
        "  SelectShells();\n"
        "  if (myOffsetShape.IsNull())\n"
        "  {\n"
        f"    // {tag_of('select-shells-null')}: Deboucle3D dropped every shell.\n"
        "    myError = BRepOffset_NullOffset;\n"
        "    return;\n"
        "  }\n",
    ),
    Edit(
        OFFSET,
        "make-solid-null",
        "void BRepOffset_MakeOffset::MakeSolid(const Message_ProgressRange& theRange)\n"
        "{\n"
        "  if (myOffsetShape.IsNull())\n"
        "  {\n"
        "    return;\n"
        "  }",
        "void BRepOffset_MakeOffset::MakeSolid(const Message_ProgressRange& theRange)\n"
        "{\n"
        "  if (myOffsetShape.IsNull())\n"
        "  {\n"
        f"    // {tag_of('make-solid-null')}\n"
        "    myError = BRepOffset_NullOffset;\n"
        "    return;\n"
        "  }",
    ),
    Edit(
        BOPTOOLS,
        "internal-face-classifier",
        "  if (aExp.More() && iRet != 2)\n"
        "  {\n"
        "    return iRet == 1;\n"
        "  }\n"
        "  //\n"
        "  //========================================\n"
        "  // 2. Classify face using classifier\n"
        "  //\n"
        "  TopAbs_State                                                  aState;\n"
        "  NCollection_IndexedMap<TopoDS_Shape, TopTools_ShapeMapHasher> aBounds;\n"
        "  //\n"
        "  TopExp::MapShapes(theSolid, TopAbs_EDGE, aBounds);\n"
        "  //\n"
        "  aState = BOPTools_AlgoTools::ComputeState(theFace, theSolid, theTol, aBounds, theContext);\n"
        "  return aState == TopAbs_IN;\n",
        "  if (aExp.More() && iRet == 0)\n"
        "  {\n"
        "    return false;\n"
        "  }\n"
        "  //\n"
        "  //========================================\n"
        "  // 2. Classify face using classifier\n"
        "  //\n"
        f"  // {tag_of('internal-face-classifier')}\n"
        "  // The angle method can pick the face itself as the face \"off\" the solid\n"
        "  // even when the face only touches the solid along an existing edge (for\n"
        "  // example two tangent tori whose seams coincide). In that case it reports\n"
        "  // an external face as internal. Corroborate every angle-based IN with the\n"
        "  // classifier. A face lying exactly on the boundary (ON) is still internal.\n"
        "  const bool bAngleIN = (iRet == 1);\n"
        "  TopAbs_State                                                  aState;\n"
        "  NCollection_IndexedMap<TopoDS_Shape, TopTools_ShapeMapHasher> aBounds;\n"
        "  //\n"
        "  TopExp::MapShapes(theSolid, TopAbs_EDGE, aBounds);\n"
        "  //\n"
        "  aState = BOPTools_AlgoTools::ComputeState(theFace, theSolid, theTol, aBounds, theContext);\n"
        "  return aState == TopAbs_IN || (bAngleIN && aState == TopAbs_ON);\n",
    ),
]


def apply(src: Path) -> tuple[int, int]:
    """Apply every edit; return (applied, already_applied)."""
    applied = 0
    already = 0
    for edit in EDITS:
        path = src / edit.path
        if not path.is_file():
            raise FileNotFoundError(edit.path)
        text = path.read_text()
        tag = tag_of(edit.tag)
        if tag in text:
            already += 1
            continue
        count = text.count(edit.old)
        if count != 1:
            raise ValueError(f"{edit.path}: {edit.tag} matched {count} time(s), expected 1")
        path.write_text(text.replace(edit.old, edit.new, 1))
        applied += 1
    return applied, already


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: prepare-occt-robust.py SRC", file=sys.stderr)
        return 2
    src = Path(argv[1])
    if not (src / "src" / "FoundationClasses").is_dir():
        print(f"prepare-occt-robust: {src} does not look like an OCCT source tree", file=sys.stderr)
        return 2
    try:
        applied, already = apply(src)
    except FileNotFoundError as error:
        print(f"prepare-occt-robust: missing {error}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"prepare-occt-robust: {error}", file=sys.stderr)
        return 1
    print(f"prepare-occt-robust: applied {applied} edit(s), {already} already patched")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
