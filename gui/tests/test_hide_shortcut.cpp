#include "../srb_hide_shortcut.h"

int main() {
    using srb::parse_hide_shortcut;
    const auto standard = parse_hide_shortcut("Ctrl+Shift+H");
    if (!standard || standard->modifiers != 6 || standard->key != 'H') return 1;
    const auto changed = parse_hide_shortcut("shift-ctrl-h");
    if (!changed || changed->modifiers != 6 || changed->key != 'H') return 2;
    const auto f9 = parse_hide_shortcut("Alt+Ctrl+F9");
    if (!f9 || f9->modifiers != 3 || f9->key != 0x78) return 3;
    const auto end = parse_hide_shortcut("Win+fin");
    if (!end || end->modifiers != 8 || end->key != 0x23) return 4;
    const auto pgup = parse_hide_shortcut("Ctrl+PgUp");
    if (!pgup || pgup->key != 0x21) return 5;
    for (auto bad : {"", "H", "Ctrl", "Ctrl+H+J", "Ctrl+F25", "Shift+?"})
        if (parse_hide_shortcut(bad)) return 6;
    return 0;
}
