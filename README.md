# Luma · Voice memory across phone calls

Luma is a French-speaking AI sales agent built by SAWM. This macOS browser demo tests what happens when a call drops. On the callback, Basira compares the caller’s voice with the enrolled voiceprint. Once the caller is recognised, Luma can pick up an open question or continue a sales follow-up using Basira Liquid Memory.

## Try two calls

1. Follow the [Mac setup guide](SETUP.md). Choose **Faire sonner** (ring), agree to voice enrolment, then **Décrocher** (answer). Allow microphone access.
2. Ask in French about something specific. For example, *« Je dessine le soir. Combien de temps tient la batterie ? »* The demonstration product is a fictional €49 desk lamp. On the first call the app collects about three seconds of usable speech, over one or more turns, and shows when enrolment succeeds.
3. Choose **Couper la ligne** (drop the call), answer the callback and speak again. When the interface confirms the voice match for this call, ask *« On en était où ? »* (“Where were we?”). Listen for the drawing use case or the battery question.
4. With their permission, have a second person answer a callback. Luma can speak with that person while keeping the first caller’s conversation private. Choose **Terminer l’appel** to end the session.

The default contact on a new line is Camille. Set `SAWM_APPEL_CONTACT` before the first launch to choose a different name. An existing line retains its contact. Set `SAWM_APPEL_ETAT` to a new directory to start a separate test profile.

## How recognition and recall work

The simulated line selects the expected contact. Basira verifies a new speech sample against that contact’s voiceprint. Saying the expected name alone never grants access to the contact’s memories. A short greeting can require a few more words.

After recognition, DeepSeek Flash uses the conversation and relevant excerpts retrieved from Basira to respond. The agent can revisit an objection, check whether a preference still holds and respond to a change of mind. Luma yields when the caller starts talking and can briefly acknowledge a pause while a slower answer is being prepared.

## Speech, memory and deletion

Apple Speech transcribes French locally and Kokoro synthesises Luma’s voice on the Mac. With the caller’s consent, Basira receives speech samples required for enrolment and verification and stores written interactions for the profile. DeepSeek receives the text and context needed for the response. Credentials are supplied on the machine running the demo.

**Supprimer mon empreinte de Basira** removes the voiceprint, clears the local conversation and unlinks the voice from its memories. Written history already stored in Basira has a separate retention lifecycle.

## Test evidence

In a synthetic callback, Luma retrieved the caller’s preference for violet watercolours and used it to suggest how to judge the lamp’s colour rendering. The colour was in the retrieved evidence and absent from the callback question and the dialogue history supplied to the model. The recorded run includes separate timings for voice comparison, recall and synthesis. [Version 5 callback record](essais/reprise-apres-coupure-v5.json)

A separate test matched the same synthetic voice speaking two different phrases. After the voiceprint was deleted, the identification returned *unknown*. [Voice enrolment and deletion record](essais/verification-vocale.json)

The repository includes the Basira Python SDK used for the demo, the affect-state module shared with SAWM’s agent experiments, the browser interface and the test suite. The spoken experience, interface labels and original test records are in French.
