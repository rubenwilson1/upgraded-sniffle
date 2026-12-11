#pragma once

#include <QHash>
#include <QString>
#include <QStringList>
#include <optional>

namespace srb {
struct HideShortcut { unsigned modifiers; unsigned key; };

// Win32 values, kept separate from platform headers so parsing can be tested
// without registering a system-wide keyboard shortcut.
inline std::optional<HideShortcut> parse_hide_shortcut(QString text) {
    static const QHash<QString, unsigned> mods = {
        {"ctrl", 2}, {"control", 2}, {"alt", 1}, {"shift", 4},
        {"meta", 8}, {"win", 8},
    };
    static const QHash<QString, unsigned> named = {
        {"space",0x20}, {"backspace",0x08}, {"tab",0x09}, {"return",0x0d},
        {"enter",0x0d}, {"esc",0x1b}, {"escape",0x1b}, {"delete",0x2e},
        {"del",0x2e}, {"supr",0x2e}, {"insert",0x2d}, {"ins",0x2d},
        {"home",0x24}, {"inicio",0x24}, {"end",0x23}, {"fin",0x23},
        {"pageup",0x21}, {"pgup",0x21}, {"prior",0x21}, {"avpag",0x21},
        {"repag",0x22}, {"pagedown",0x22}, {"pgdown",0x22}, {"next",0x22},
        {"up",0x26}, {"down",0x28}, {"left",0x25}, {"right",0x27},
        {"print",0x2c}, {"scrolllock",0x91}, {"pause",0x13},
    };
    unsigned modifiers = 0, keycode = 0;
    for (const QString& piece : text.replace('-', '+').toLower().split('+', Qt::SkipEmptyParts)) {
        const QString key = piece.trimmed();
        if (key.isEmpty()) continue;
        if (const auto mod = mods.value(key)) { modifiers |= mod; continue; }
        if (keycode) return std::nullopt;
        if (key.size() == 1) {
            const unsigned c = key.at(0).toUpper().unicode();
            if ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')) keycode = c;
        } else if (key.startsWith('f')) {
            bool ok = false;
            const auto number = key.mid(1).toUInt(&ok);
            if (ok && number >= 1 && number <= 24) keycode = 0x6f + number;
        }
        if (!keycode) keycode = named.value(key);
        if (!keycode) return std::nullopt;
    }
    if (!modifiers || !keycode) return std::nullopt;
    return HideShortcut{modifiers, keycode};
}
} // namespace srb
