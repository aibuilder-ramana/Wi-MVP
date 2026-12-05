import { LegalPage } from "@/components/LegalPage";

export const metadata = { title: "Wi Experts · Privacy Notice" };

export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy Notice">
      <p>
        To run Wi Experts we store your phone number, name, email, profile, the source you share
        (LinkedIn text or résumé text), your expertises, your prices, and the result of checks such as
        your real-person check. We do not store your résumé file, your voice recording, your ID photo
        or your ID number; we store only the extracted text and the result of the check.
      </p>
      <p>
        We use this information to build and show your profile, to match you with people who need your
        help, and to keep the service safe. Google is used only to confirm your name and email. OpenAI
        is used to write profile suggestions and to transcribe voice notes; nothing is sent to OpenAI
        except the text or audio needed for that step.
      </p>
      <p>
        We do not sell your personal data. We share it only with the service providers that help us
        run Wi, under their own terms, or when the law requires it.
      </p>
      <p>
        You can ask to see, correct or delete your information by writing to privacy@getwi.app. This is
        placeholder text for the beta; the final notice will be reviewed before public launch.
      </p>
    </LegalPage>
  );
}
