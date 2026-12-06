import Foundation
import Speech
@preconcurrency import AVFAudio
import CoreMedia

// Framed PCM16 mono 16kHz on stdin, JSON-lines partial/final text on stdout.
// A zero-size frame ends the utterance. No microphone, files or cloud STT.
@main struct Flux {
    static func send(_ text: String, _ final: Bool) {
        let obj: [String:Any] = ["text":text,"final":final]
        if let data=try? JSONSerialization.data(withJSONObject: obj) {
            FileHandle.standardOutput.write(data + Data([10]))
        }
    }
    static func exact(_ count: Int) throws -> Data {
        var out=Data()
        while out.count<count {
            guard let d=try FileHandle.standardInput.read(upToCount:count-out.count), !d.isEmpty else { break }
            out.append(d)
        }
        return out
    }
    static func installed(_ locales: [Locale], requested: String) -> Locale? {
        return locales.first(where: { $0.identifier.replacingOccurrences(of:"_",with:"-").lowercased()==requested.lowercased() })
            ?? locales.first(where: { $0.language.languageCode?.identifier==String(requested.prefix(2)) })
    }
    static func stream<M: SpeechModule>(_ module: M, text: (M.Result) -> String) async throws {
            let engine=SpeechAnalyzer(modules:[module],options:.init(priority:.userInitiated,modelRetention:.processLifetime))
            guard let format=await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith:[module]),
                  let input=AVAudioFormat(commonFormat:.pcmFormatFloat32,sampleRate:16000,channels:1,interleaved:false),
                  let converter=AVAudioConverter(from:input,to:format) else { exit(3) }
            let (sequence,continuation)=AsyncStream<AnalyzerInput>.makeStream()
            try await engine.prepareToAnalyze(in:format)
            try await engine.start(inputSequence:sequence)
            let reader=Task.detached {
                var frames: Int64=0
                defer { continuation.finish() }
                while true {
                    let head=try exact(4)
                    if head.count != 4 { break }
                    let n=head.reduce(0) { ($0<<8) | Int($1) }
                    if n==0 { break }
                    guard n<=64000 && n%2==0 else { throw NSError(domain:"PCM",code:1) }
                    let data=try exact(n)
                    guard data.count==n else { break }
                    let count=n/2
                    let source=AVAudioPCMBuffer(pcmFormat:input,frameCapacity:AVAudioFrameCount(count))!
                    source.frameLength=AVAudioFrameCount(count)
                    data.withUnsafeBytes { (bytes:UnsafeRawBufferPointer) in
                        let samples=bytes.bindMemory(to:Int16.self)
                        for i in 0..<count { source.floatChannelData![0][i]=Float(Int16(littleEndian:samples[i]))/32768 }
                    }
                    let capacity=AVAudioFrameCount(Double(count)*format.sampleRate/16000+64)
                    let dest=AVAudioPCMBuffer(pcmFormat:format,frameCapacity:capacity)!
                    var supplied=false; var conversionError:NSError?
                    let status=converter.convert(to:dest,error:&conversionError) { _, flag in
                        if supplied { flag.pointee = .noDataNow; return nil }
                        supplied=true;flag.pointee = .haveData;return source
                    }
                    if status == .error { throw conversionError ?? NSError(domain:"Convert",code:1) }
                    // The converter may round a chunk by one native-rate sample.
                    // Timestamp the actual converted output to avoid overlapping
                    // buffers (DictationTranscriber rejects even tiny overlaps).
                    if dest.frameLength>0 {
                        continuation.yield(AnalyzerInput(buffer:dest,bufferStartTime:CMTime(value:frames,timescale:Int32(format.sampleRate))))
                        frames+=Int64(dest.frameLength)
                    }
                }
            }
            let finalizer=Task {
                try await reader.value
                try await engine.finalizeAndFinishThroughEndOfInput()
            }
            var stable=""; var last=""
            for try await result in module.results {
                let current=text(result)
                last=(stable+" "+current).trimmingCharacters(in:.whitespacesAndNewlines)
                send(last,false)
                if result.isFinal { stable=last }
            }
            try await finalizer.value
            send(last,true)
    }
    static func main() async {
        do {
            var args=Array(CommandLine.arguments.dropFirst())
            var requested="fr-FR"
            if args.first=="--locale" {
                guard args.count==2 else { exit(2) }
                switch args[1].replacingOccurrences(of:"_",with:"-").lowercased() {
                case "fr","fr-fr":requested="fr-FR"
                case "en","en-us":requested="en-US"
                default:exit(2)
                }
                args.removeAll()
            }
            guard args.isEmpty else { exit(2) }
            if let locale=installed(await SpeechTranscriber.installedLocales,requested:requested) {
                let module=SpeechTranscriber(locale:locale,preset:.progressiveTranscription)
                try await stream(module) { String($0.text.characters) };return
            }
            if let locale=installed(await DictationTranscriber.installedLocales,requested:requested) {
                let module=DictationTranscriber(locale:locale,preset:.progressiveLongDictation)
                try await stream(module) { String($0.text.characters) };return
            }
            exit(3)
        } catch { exit(4) }
    }
}
