import Foundation
import Speech
import AVFAudio

// Analyse de fichiers éphémères uniquement, sans micro ni téléchargement de modèle.
@main struct Transcription {
    static func installedFrench(_ locales: [Locale]) -> Locale? {
        return locales.first(where: { $0.identifier.replacingOccurrences(of: "_", with: "-").lowercased() == "fr-fr" })
            ?? locales.first(where: { $0.language.languageCode?.identifier == "fr" })
    }
    static func vendeur(_ engine: SpeechAnalyzer) async throws {
        let context = AnalysisContext()
        context.contextualStrings[.general] = ["Luma", "lampe de bureau", "luminosité", "rechargeable"]
        try await engine.setContext(context)
    }
    static func main() async {
        do {
            let args = Array(CommandLine.arguments.dropFirst())
            if let locale = installedFrench(await SpeechTranscriber.installedLocales) {
                let module = SpeechTranscriber(locale: locale, preset: .transcription)
                if args == ["--probe"] { print("Apple SpeechTranscriber " + locale.identifier); return }
                guard args.count == 1 else { exit(2) }
                let file = try AVAudioFile(forReading: URL(fileURLWithPath: args[0]))
                let engine = SpeechAnalyzer(modules: [module])
                try await vendeur(engine)
                async let analysis: Void = engine.start(inputAudioFile: file, finishAfterFile: true)
                var segments: [String] = []
                for try await result in module.results { segments.append(String(result.text.characters)) }
                try await analysis
                print(segments.joined(separator: " ")); return
            }
            if let locale = installedFrench(await DictationTranscriber.installedLocales) {
                let module = DictationTranscriber(locale: locale, preset: .shortDictation)
                if args == ["--probe"] { print("Apple DictationTranscriber " + locale.identifier); return }
                guard args.count == 1 else { exit(2) }
                let file = try AVAudioFile(forReading: URL(fileURLWithPath: args[0]))
                let engine = SpeechAnalyzer(modules: [module])
                try await vendeur(engine)
                async let analysis: Void = engine.start(inputAudioFile: file, finishAfterFile: true)
                var segments: [String] = []
                for try await result in module.results { segments.append(String(result.text.characters)) }
                try await analysis
                print(segments.joined(separator: " ")); return
            }
            FileHandle.standardError.write(Data("Aucun modèle français installé\n".utf8)); exit(3)
        } catch {
            FileHandle.standardError.write(Data("Transcription locale indisponible\n".utf8)); exit(4)
        }
    }
}
