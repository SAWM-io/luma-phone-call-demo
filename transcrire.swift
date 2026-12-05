import Foundation
import Speech
import AVFAudio

// Analyse de fichiers éphémères uniquement, sans micro ni téléchargement de modèle.
@main struct Transcription {
    static func installed(_ locales: [Locale], requested: String) -> Locale? {
        return locales.first(where: { $0.identifier.replacingOccurrences(of: "_", with: "-").lowercased() == requested.lowercased() })
            ?? locales.first(where: { $0.language.languageCode?.identifier == String(requested.prefix(2)) })
    }
    static func vendeur(_ engine: SpeechAnalyzer, locale: String) async throws {
        let context = AnalysisContext()
        context.contextualStrings[.general] = locale.hasPrefix("en")
            ? ["Luma", "desk lamp", "brightness", "rechargeable"]
            : ["Luma", "lampe de bureau", "luminosité", "rechargeable"]
        try await engine.setContext(context)
    }
    static func main() async {
        do {
            var args = Array(CommandLine.arguments.dropFirst())
            var requested = "fr-FR"
            if args.first == "--locale" {
                guard args.count >= 3 else { exit(2) }
                switch args[1].replacingOccurrences(of: "_", with: "-").lowercased() {
                case "fr", "fr-fr": requested = "fr-FR"
                case "en", "en-us": requested = "en-US"
                default: exit(2)
                }
                args.removeFirst(2)
            }
            if args == ["--list-locales"] {
                let out = ["speech_transcriber": await SpeechTranscriber.installedLocales.map { $0.identifier }.sorted(),
                           "dictation_transcriber": await DictationTranscriber.installedLocales.map { $0.identifier }.sorted()]
                let data = try JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
                FileHandle.standardOutput.write(data + Data([10])); return
            }
            guard args.count == 1 else { exit(2) }
            if let locale = installed(await SpeechTranscriber.installedLocales, requested: requested) {
                let module = SpeechTranscriber(locale: locale, preset: .transcription)
                if args == ["--probe"] { print("Apple SpeechTranscriber " + locale.identifier); return }
                guard args.count == 1 else { exit(2) }
                let file = try AVAudioFile(forReading: URL(fileURLWithPath: args[0]))
                let engine = SpeechAnalyzer(modules: [module])
                try await vendeur(engine, locale: requested)
                async let analysis: Void = engine.start(inputAudioFile: file, finishAfterFile: true)
                var segments: [String] = []
                for try await result in module.results { segments.append(String(result.text.characters)) }
                try await analysis
                print(segments.joined(separator: " ")); return
            }
            if let locale = installed(await DictationTranscriber.installedLocales, requested: requested) {
                let module = DictationTranscriber(locale: locale, preset: .shortDictation)
                if args == ["--probe"] { print("Apple DictationTranscriber " + locale.identifier); return }
                guard args.count == 1 else { exit(2) }
                let file = try AVAudioFile(forReading: URL(fileURLWithPath: args[0]))
                let engine = SpeechAnalyzer(modules: [module])
                try await vendeur(engine, locale: requested)
                async let analysis: Void = engine.start(inputAudioFile: file, finishAfterFile: true)
                var segments: [String] = []
                for try await result in module.results { segments.append(String(result.text.characters)) }
                try await analysis
                print(segments.joined(separator: " ")); return
            }
            FileHandle.standardError.write(Data("Requested transcription language is not installed\n".utf8)); exit(3)
        } catch {
            FileHandle.standardError.write(Data("Transcription locale indisponible\n".utf8)); exit(4)
        }
    }
}
