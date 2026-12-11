#include "../srb_hourly_exclusions.h"

int main() {
    using srb::exclusion_minutes_of_day;
    using srb::exclusion_schedules;
    QJsonObject legacy{{"hours", QJsonArray{8, 9}}, {"days", QJsonArray{0, 3}}};
    const auto toks = exclusion_minutes_of_day(legacy, true);
    if (toks != QList<int>{509, 539, 569, 599}) return 1;
    const auto hourly = exclusion_minutes_of_day(legacy, false);
    if (hourly.size() != 120 || hourly.first() != 480 || hourly.last() != 599) return 2;
    legacy.insert("minutes", QJsonArray{0, 15, 25, 61});
    if (exclusion_minutes_of_day(legacy, false) != QList<int>{480, 495, 505, 540, 555, 565}) return 3;
    legacy.insert("schedules", QJsonArray{QJsonArray{9, 29}, QJsonArray{8, 59},
        QJsonArray{9, 29}, QJsonArray{24, 29}, QJsonArray{3}});
    const auto explicit_times = exclusion_minutes_of_day(legacy, true);
    if (explicit_times != QList<int>{539, 569}) return 4;
    if (exclusion_schedules(explicit_times) != QJsonArray{QJsonArray{8, 59}, QJsonArray{9, 29}}) return 5;
    legacy.insert("schedules", QJsonArray{});
    if (!exclusion_minutes_of_day(legacy, true).isEmpty()) return 6;
    return 0;
}
