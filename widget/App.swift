import AppKit
import SwiftUI
import WidgetKit

/// 위젯을 담는 앱. 위젯을 누르거나 앱을 열면 브라우저에서 달력을 열고 위젯을 새로 고친다.
final class Delegate: NSObject, NSApplicationDelegate {
    private var opened = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        if CommandLine.arguments.contains("--reload") { finish(); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.open() }
    }
    func application(_ application: NSApplication, open urls: [URL]) { open() }

    private func open() {
        guard !opened else { return }
        opened = true
        NSWorkspace.shared.open(serverURL)
        finish()
    }
    private func finish() {
        WidgetCenter.shared.reloadAllTimelines()
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { NSApp.terminate(nil) }
    }
}

@main
enum Main {
    static func main() {
        let app = NSApplication.shared
        let delegate = Delegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
    }
}
