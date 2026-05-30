from pymol import cmd


def ligand_box(pdb_path, obj_name, resn, margin=10.0, min_size=20.0):
    cmd.reinitialize()
    cmd.load(pdb_path, obj_name)
    model = cmd.get_model(f"{obj_name} and resn {resn}")
    coords = [atom.coord for atom in model.atom]
    if not coords:
        raise RuntimeError(f"No atoms found for ligand {resn} in {pdb_path}")

    xs = [c[0] for c in coords]
    ys = [c[1] for c in coords]
    zs = [c[2] for c in coords]
    center = (
        sum(xs) / len(xs),
        sum(ys) / len(ys),
        sum(zs) / len(zs),
    )
    size = (
        max(max(xs) - min(xs) + margin, min_size),
        max(max(ys) - min(ys) + margin, min_size),
        max(max(zs) - min(zs) + margin, min_size),
    )
    return center, size, len(coords)


def main():
    targets = [
        ("receptors/1M17_ref.pdb", "m1m17", "AQ4"),
        ("receptors/4EJN_ref.pdb", "m4ejn", "0R4"),
    ]

    blocks = []
    for pdb_path, obj_name, resn in targets:
        center, size, atom_count = ligand_box(pdb_path, obj_name, resn)
        blocks.append(
            "\n".join(
                [
                    f"[{pdb_path} ligand {resn} atoms {atom_count}]",
                    f"center_x = {center[0]:.3f}",
                    f"center_y = {center[1]:.3f}",
                    f"center_z = {center[2]:.3f}",
                    f"size_x = {size[0]:.3f}",
                    f"size_y = {size[1]:.3f}",
                    f"size_z = {size[2]:.3f}",
                ]
            )
        )

    output = "\n\n".join(blocks) + "\n"
    print(output)
    with open("ligand_box_centers.txt", "w", encoding="utf-8") as handle:
        handle.write(output)
    cmd.quit()


if __name__ in ("__main__", "pymol"):
    main()
