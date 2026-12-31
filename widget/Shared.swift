import SwiftUI
import WidgetKit

let serverURL = URL(string: "http://127.0.0.1:8420")!
let openURL = URL(string: "jobcalendar://open")!

struct Posting: Codable, Identifiable {
    let id: Int
    let company: String
    let title: String
    let roles: [String]
    let deadline_on: String?
    let deadline_time: String?
    let closed_at: String?
    let starred: Bool
    let hidden: Bool
    let applied: Bool
}

private struct Response: Codable { let postings: [Posting] }

/// 날짜는 모두 한국 시간으로 다룬다.
enum Day {
    static var calendar: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Asia/Seoul")!
        c.locale = Locale(identifier: "ko_KR")
        return c
    }()
    static func key(_ date: Date) -> String {
        let p = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", p.year!, p.month!, p.day!)
    }
    static func date(_ key: String) -> Date? {
        let p = key.split(separator: "-").compactMap { Int($0) }
        guard p.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: p[0], month: p[1], day: p[2]))
    }
    static func left(_ key: String, from now: Date) -> Int {
        guard let day = date(key) else { return 0 }
        return calendar.dateComponents([.day], from: calendar.startOfDay(for: now), to: day).day ?? 0
    }
}

struct Entry: TimelineEntry {
    let date: Date
    let postings: [Posting]
    let offline: Bool

    /// 아직 지원하지 않았고 마감 전인 공고. 마감이 빠른 순서, 같은 날이면 관심 공고 먼저.
    var upcoming: [Posting] {
        let today = Day.key(date)
        let p = Day.calendar.dateComponents([.hour, .minute], from: date)
        let clock = String(format: "%02d:%02d", p.hour!, p.minute!)
        return postings.filter {
            guard let day = $0.deadline_on, !$0.applied, $0.closed_at == nil else { return false }
            if day == today, let time = $0.deadline_time { return time > clock }
            return day >= today
        }.sorted { ($0.deadline_on!, $0.starred ? 0 : 1, $0.company) < ($1.deadline_on!, $1.starred ? 0 : 1, $1.company) }
    }
}

enum Loader {
    private static let cache = "postings"

    static func load() async -> ([Posting], offline: Bool) {
        var request = URLRequest(url: serverURL.appending(path: "api/postings"))
        request.timeoutInterval = 8
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if let (data, response) = try? await URLSession.shared.data(for: request),
           (response as? HTTPURLResponse)?.statusCode == 200,
           let postings = try? JSONDecoder().decode(Response.self, from: data).postings.filter({ !$0.hidden }) {
            UserDefaults.standard.set(try? JSONEncoder().encode(postings), forKey: cache)
            return (postings, false)
        }
        let saved = UserDefaults.standard.data(forKey: cache).flatMap { try? JSONDecoder().decode([Posting].self, from: $0) }
        return (saved ?? [], true)
    }
}
