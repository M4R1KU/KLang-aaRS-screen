"""The built-in colours of the origin organisms (plain data; ``core.organisms`` uses them unless the settings ``organisms.*`` change them, and the settings' definitions
use them as their defaults)."""

ORGANISM_COLORS: dict[str, str] = {
    "Methanosarcina barkeri": "#9DBCE3",  # blue
    "Methanosarcina mazei": "#FFC59A",  # orange
    "Methanomethylophilus alvus": "#B4DFA6",  # green
    "Methanocaldococcus jannaschii": "#F4A8A8",  # red
    "methanogenic archaeon ISO4-G1": "#CDB5E0",  # purple
    "chimera M. barkeri / M. mazei": "#D8BEA4",  # brown
    "chimera M. evestigatum / M. mazei": "#A5DFDA",  # cyan
}
SPARE_COLORS = ("#F7B9D6", "#D6E69C", "#B9BDF2", "#F0D79A", "#9FD9BE", "#E8B7E8")
UNKNOWN_COLOR = "#D9D5D2"  # no organism recorded
