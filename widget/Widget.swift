import SwiftUI
import WidgetKit

struct Provider: TimelineProvider {
    func placeholder(in context: Context) -> Entry { Entry(date: .now, postings: [], offline: false) }

    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) {
        Task { let (postings, offline) = await Loader.load(); completion(Entry(date: .now, postings: postings, offline: offline)) }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        Task {
            let now = Date.now
            let (postings, offline) = await Loader.load()
            let midnight = Day.calendar.startOfDay(for: Day.calendar.date(byAdding: .day, value: 1, to: now)!)
            let entries = [now, midnight].map { Entry(date: $0, postings: postings, offline: offline) }
            completion(Timeline(entries: entries, policy: .after(now.addingTimeInterval(offline ? 300 : 1800))))
        }
    }
}

@main
struct JobCalendarWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "JobCalendar", provider: Provider()) { entry in
            JobView(entry: entry)
                .environment(\.colorScheme, .light)
                .containerBackground(.white, for: .widget)
                .widgetURL(openURL)
        }
        .configurationDisplayName("채용공고 달력")
        .description("마감이 다가오는 구매·SCM·해외영업 공고를 보여줍니다.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
    }
}
