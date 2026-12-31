import SwiftUI
import WidgetKit

extension Color {
    init(hex: UInt32) {
        self.init(red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255)
    }
    static let ink = Color(hex: 0x15211c), soft = Color(hex: 0x4b5c54), green = Color(hex: 0x0f4a37)
    static let holiday = Color(hex: 0xc8102e), saturday = Color(hex: 0x1450b4), line = Color(hex: 0xcdd8d2)
    static func role(_ name: String) -> Color {
        switch name { case "구매": Color(hex: 0x855000); case "SCM": Color(hex: 0x6236ab); default: Color(hex: 0x00646e) }
    }
    static func weekday(_ index: Int) -> Color { index == 0 ? .holiday : index == 6 ? .saturday : .ink }
}

func numeral(_ size: CGFloat) -> Font { .system(size: size, weight: .heavy).width(.expanded) }

struct Badge: View {
    let role: String
    var body: some View {
        Text(role == "해외영업" ? "해외" : role)
            .font(.system(size: 10, weight: .bold)).foregroundStyle(.white)
            .padding(.horizontal, 4).padding(.vertical, 1.5)
            .background(Color.role(role), in: RoundedRectangle(cornerRadius: 3))
    }
}

struct Row: View {
    let posting: Posting
    let now: Date
    var body: some View {
        let left = Day.left(posting.deadline_on!, from: now)
        HStack(spacing: 6) {
            Badge(role: posting.roles.first ?? "")
            Text(posting.company).font(.system(size: 12, weight: .semibold)).foregroundStyle(Color.ink).lineLimit(1)
            if posting.starred { Image(systemName: "star.fill").font(.system(size: 8)).foregroundStyle(Color.green) }
            Spacer(minLength: 4)
            Text(left == 0 ? "오늘" : left == 1 ? "내일" : "D-\(left)")
                .font(.system(size: 12, weight: .bold)).monospacedDigit()
                .foregroundStyle(left <= 1 ? Color.holiday : Color.soft).fixedSize()
        }
        .accessibilityElement(children: .combine)
    }
}

struct Today: View {
    let entry: Entry
    var size: CGFloat = 58
    var body: some View {
        let p = Day.calendar.dateComponents([.month, .day, .weekday], from: entry.date)
        VStack(alignment: .leading, spacing: 2) {
            Text("\(p.month!)월 \(["일", "월", "화", "수", "목", "금", "토"][p.weekday! - 1])요일")
                .font(.system(size: 12, weight: .bold)).foregroundStyle(Color.ink)
            Text("\(p.day!)").font(numeral(size)).foregroundStyle(Color.weekday(p.weekday! - 1))
                .lineLimit(1).minimumScaleFactor(0.6)
        }
    }
}

struct Counts: View {
    let entry: Entry
    var body: some View {
        let days = entry.upcoming.map { Day.left($0.deadline_on!, from: entry.date) }
        VStack(alignment: .leading, spacing: 1) {
            line("오늘 마감", days.filter { $0 == 0 }.count)
            line("7일 안", days.filter { $0 <= 7 }.count)
        }
    }
    func line(_ name: String, _ count: Int) -> some View {
        HStack(spacing: 4) {
            Text(name).foregroundStyle(Color.soft)
            Text("\(count)건").fontWeight(.bold).foregroundStyle(Color.ink)
        }.font(.system(size: 12))
    }
}

struct Month: View {
    let entry: Entry
    /// 이번 달에 남은 마감이 없으면 다음 마감이 있는 달을 보여준다.
    var first: Date {
        let shown = entry.upcoming.first?.deadline_on.flatMap(Day.date) ?? entry.date
        return Day.calendar.date(from: Day.calendar.dateComponents([.year, .month], from: shown))!
    }
    var weeks: Int { Day.calendar.range(of: .weekOfMonth, in: .month, for: first)!.count }

    var body: some View {
        let c = Day.calendar
        let first = first
        let count = c.range(of: .day, in: .month, for: first)!.count
        let lead = c.component(.weekday, from: first) - 1
        let due = Set(entry.upcoming.compactMap(\.deadline_on))
        let today = Day.key(entry.date)
        Text("\(c.component(.month, from: first))월 마감").font(.system(size: 12, weight: .bold)).foregroundStyle(Color.ink)
        Grid(horizontalSpacing: 0, verticalSpacing: 2) {
            GridRow { ForEach(0..<7, id: \.self) { i in
                Text(["일", "월", "화", "수", "목", "금", "토"][i]).font(.system(size: 10, weight: .bold))
                    .foregroundStyle(Color.weekday(i)).frame(maxWidth: .infinity)
            } }
            ForEach(0..<weeks, id: \.self) { week in
                GridRow { ForEach(0..<7, id: \.self) { i in
                    let day = week * 7 + i - lead + 1
                    if day < 1 || day > count { Color.clear.frame(height: 18) } else {
                        let key = Day.key(c.date(byAdding: .day, value: day - 1, to: first)!)
                        let marked = due.contains(key)
                        Text("\(day)").font(.system(size: 12, weight: marked ? .heavy : .medium)).monospacedDigit()
                            .foregroundStyle(marked ? .white : Color.weekday(i))
                            .frame(width: 26, height: 18)
                            .background(marked ? Color.green : .clear, in: RoundedRectangle(cornerRadius: 4))
                            .overlay { if key == today { RoundedRectangle(cornerRadius: 4).strokeBorder(Color.holiday, lineWidth: 2) } }
                            .frame(maxWidth: .infinity)
                    }
                } }
            }
        }
    }
}

struct JobView: View {
    @Environment(\.widgetFamily) private var environmentFamily
    let entry: Entry
    var forced: WidgetFamily? = nil

    var body: some View {
        switch forced ?? environmentFamily {
        case .systemSmall:
            VStack(alignment: .leading) { Today(entry: entry); Spacer(minLength: 0); status(Counts(entry: entry)) }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        case .systemMedium:
            HStack(spacing: 14) {
                VStack(alignment: .leading) { Today(entry: entry, size: 48); Spacer(minLength: 0); status(Counts(entry: entry)) }
                    .frame(width: 96, alignment: .leading)
                Rectangle().fill(Color.line).frame(width: 1)
                list(5)
            }
        default:
            let month = Month(entry: entry)
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .bottom) { Today(entry: entry, size: 46); Spacer(); status(Counts(entry: entry)) }
                month
                Rectangle().fill(Color.ink).frame(height: 1.5)
                list(month.weeks > 5 ? 4 : 5)
            }
        }
    }

    @ViewBuilder func status(_ counts: Counts) -> some View {
        if entry.offline { Text("달력 서버가\n꺼져 있음").font(.system(size: 11, weight: .semibold)).foregroundStyle(Color.holiday) } else { counts }
    }

    @ViewBuilder func list(_ limit: Int) -> some View {
        let items = entry.upcoming
        VStack(alignment: .leading, spacing: 7) {
            if items.isEmpty {
                Text(entry.offline ? "공고를 불러오지 못했습니다" : "마감이 다가오는 공고가 없습니다").font(.system(size: 12)).foregroundStyle(Color.soft)
            }
            ForEach(items.prefix(limit)) { Row(posting: $0, now: entry.date) }
            Spacer(minLength: 0)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}
