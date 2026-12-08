"""Gibt das Importergebnis einer StriePlan-Datei aus (Hilfe bei der Fehlersuche).

Aufruf:  python -m scripts.strieplan_dump pfad/zum/projekt.e-design [--alle]
Im Container:  docker compose exec app python -m scripts.strieplan_dump /data/... 
"""
import sys

from app.importers.strieplan import parse_strieplan


def main() -> None:
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    show_all = "--alle" in sys.argv
    res = parse_strieplan(open(sys.argv[1], "rb").read())
    for b in res.boards:
        print(f"\n=== {b.name}  ({len(b.rows)} Geräte)  Reihen: {', '.join(b.rails)}")
        for w in b.warnings:
            print("  Hinweis:", w)
        for r in b.rows:
            if r.category == "klemme" and not show_all:
                continue
            print(f"  {r.rail[:10]:10} {r.rcd_ref:8} {r.bmk:8} {r.description[:36]:36} {r.device_type:18} "
                  f"{r.characteristic:6} {r.rated_current:5} {r.poles:4} {r.rcd_residual_ma:4} {r.cable_cross_section}")


if __name__ == "__main__":
    main()
