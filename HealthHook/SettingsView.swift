import SwiftUI

/// Goals and AI summary times, set in the app and sent to Home Assistant with every payload (`settings`), where the
/// optional AI summary uses them. Stored in UserDefaults.
struct SummarySettings: Codable, Equatable {
    /// nil = no goal (the summary compares with the usual values only).
    var stepsGoal: Int?
    /// Minutes per day.
    var exerciseGoal: Int?
    /// Hours per night.
    var sleepGoal: Double?
    var morningOn = true
    /// Minutes after midnight.
    var morning = 8 * 60 + 30
    var eveningOn = true
    var evening = 21 * 60

    static func hhmm(_ minutes: Int) -> String {
        String(format: "%02d:%02d", minutes / 60, minutes % 60)
    }

    /// `settings` in the payload: {"goals": {"steps": 8000, …}, "summary": {"morning": "08:30", "evening": "21:00"}}
    /// (a goal or time that is off is absent).
    var payload: SettingsPayload {
        var goals: [String: Double] = [:]
        if let stepsGoal { goals["steps"] = Double(stepsGoal) }
        if let exerciseGoal { goals["exercise_time"] = Double(exerciseGoal) }
        if let sleepGoal { goals["sleep"] = sleepGoal }
        var summary: [String: String] = [:]
        if morningOn { summary["morning"] = Self.hhmm(morning) }
        if eveningOn { summary["evening"] = Self.hhmm(evening) }
        return SettingsPayload(goals: goals, summary: summary)
    }

    static func load() -> SummarySettings {
        guard let data = UserDefaults.standard.data(forKey: "summarySettings"),
              let s = try? JSONDecoder().decode(SummarySettings.self, from: data) else { return SummarySettings() }
        return s
    }

    func save() {
        UserDefaults.standard.set(try? JSONEncoder().encode(self), forKey: "summarySettings")
    }
}

struct SettingsPayload: Encodable {
    var goals: [String: Double]
    var summary: [String: String]
}

struct SettingsView: View {
    @EnvironmentObject private var sync: Sync
    @State private var draft = SummarySettings()
    @State private var loaded = false

    var body: some View {
        Form {
            Section {
                Toggle("Steps per day", isOn: isSet($draft.stepsGoal, default: 8000))
                if let goal = draft.stepsGoal {
                    Stepper(value: value($draft.stepsGoal, goal), in: 1000...40000, step: 500) {
                        Text("\(String(goal)) steps")
                    }
                }
                Toggle("Exercise per day", isOn: isSet($draft.exerciseGoal, default: 30))
                if let goal = draft.exerciseGoal {
                    Stepper(value: value($draft.exerciseGoal, goal), in: 5...300, step: 5) {
                        Text("\(String(goal)) min")
                    }
                }
                Toggle("Sleep per night", isOn: isSet($draft.sleepGoal, default: 7.5))
                if let goal = draft.sleepGoal {
                    Stepper(value: value($draft.sleepGoal, goal), in: 4...12, step: 0.25) {
                        Text("\(goal.formatted(.number.precision(.fractionLength(0...2)))) h")
                    }
                }
            } header: {
                Text("Goals")
            } footer: {
                Text("The AI summary compares your days with these goals and with your usual values. Off: usual values only.")
            }

            Section {
                Toggle("Morning summary", isOn: $draft.morningOn)
                if draft.morningOn {
                    DatePicker("Time", selection: time($draft.morning), displayedComponents: .hourAndMinute)
                }
                Toggle("Evening summary", isOn: $draft.eveningOn)
                if draft.eveningOn {
                    DatePicker("Time", selection: time($draft.evening), displayedComponents: .hourAndMinute)
                }
            } header: {
                Text("AI summary")
            } footer: {
                Text("Home Assistant writes a summary at these times (AI summary package, summary_on: schedule). Pull down on the main screen for one now.")
            }
        }
        .navigationTitle("Goals and summary")
        .onAppear {
            if !loaded {
                draft = sync.settings
                loaded = true
            }
        }
        // Sent once, when leaving the screen, not at every tap of a stepper
        .onDisappear {
            if draft != sync.settings { sync.saveSettings(draft) }
        }
    }

    private func isSet<T>(_ goal: Binding<T?>, default d: T) -> Binding<Bool> {
        Binding(get: { goal.wrappedValue != nil }, set: { goal.wrappedValue = $0 ? d : nil })
    }

    private func value<T>(_ goal: Binding<T?>, _ current: T) -> Binding<T> {
        Binding(get: { goal.wrappedValue ?? current }, set: { goal.wrappedValue = $0 })
    }

    /// Minutes after midnight ↔ a time of today for the DatePicker.
    private func time(_ minutes: Binding<Int>) -> Binding<Date> {
        Binding(
            get: {
                Calendar.current.date(bySettingHour: minutes.wrappedValue / 60, minute: minutes.wrappedValue % 60,
                                      second: 0, of: Date()) ?? Date()
            },
            set: {
                let c = Calendar.current.dateComponents([.hour, .minute], from: $0)
                minutes.wrappedValue = (c.hour ?? 0) * 60 + (c.minute ?? 0)
            }
        )
    }
}
