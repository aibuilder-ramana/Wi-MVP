import { LegalPage } from "@/components/LegalPage";

export const metadata = { title: "Wi Experts · Voice" };

export default function VoicePage() {
  return (
    <LegalPage title="Voice recording">
      <p>
        In “Tell us about you” you can talk instead of typing. When you tap the microphone, Wi records
        your voice and sends the recording to our transcription provider, OpenAI, to turn it into
        text.
      </p>
      <p>
        The audio is used only for that transcription. Wi does not keep the recording. The text comes
        back to the screen so you can read it, edit it, or discard it before saving.
      </p>
      <p>
        You can always type instead, and you can skip the question. You can withdraw this permission
        at any time; doing so stops future voice recordings.
      </p>
      <p>
        This is placeholder text for the beta. The final text will be reviewed before public launch.
      </p>
    </LegalPage>
  );
}
