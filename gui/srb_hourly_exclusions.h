#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QList>
#include <QSet>
#include <QString>
#include <algorithm>

namespace srb {
inline QList<int> exclusion_minutes_of_day(const QJsonObject& rule, bool toks) {
    QSet<int> values;
    auto add = [&](int hour, int minute) {
        if (hour >= 0 && hour < 24 && minute >= 0 && minute < 60)
            values.insert(hour * 60 + minute);
    };
    if (rule.contains(QStringLiteral("schedules"))) {
        for (const auto& item : rule.value(QStringLiteral("schedules")).toArray()) {
            const auto pair = item.toArray();
            if (pair.size() == 2) add(pair[0].toInt(-1), pair[1].toInt(-1));
        }
    } else {
        auto minutes = rule.value(QStringLiteral("minutes")).toArray();
        if (!rule.contains(QStringLiteral("minutes"))) {
            if (toks) minutes = QJsonArray{29, 59};
            else for (int i = 0; i < 60; ++i) minutes.append(i);
        }
        for (const auto& hour : rule.value(QStringLiteral("hours")).toArray())
            for (const auto& minute : minutes) add(hour.toInt(-1), minute.toInt(-1));
    }
    auto out = values.values();
    std::sort(out.begin(), out.end());
    return out;
}

inline QJsonArray exclusion_schedules(const QList<int>& times) {
    QJsonArray schedules;
    for (int time : times)
        if (time >= 0 && time < 1440) schedules.append(QJsonArray{time / 60, time % 60});
    return schedules;
}
} // namespace srb
