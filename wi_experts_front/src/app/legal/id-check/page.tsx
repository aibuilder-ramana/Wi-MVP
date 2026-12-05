import { LegalPage } from "@/components/LegalPage";

export const metadata = { title: "Wi Experts · ID check" };

export default function IdCheckPage() {
  return (
    <LegalPage title="Real-person check">
      <p>
        To help people trust who they are talking to, Wi asks experts to show a government ID once.
        The photo is used only to confirm that you are a real person and that the name on the ID
        matches the name on your Wi profile.
      </p>
      <p>
        The photo is checked and then discarded. We keep the result of the check (verified or not), the
        type of document, and the name that matched. We do not keep the photo, the document number, or
        a copy of the document.
      </p>
      <p>
        If a check fails, you may be able to try again after a short wait. If you believe the result is
        wrong, contact support so a person can review it.
      </p>
      <p>
        This is placeholder text for the beta. The final text will be reviewed before public launch.
      </p>
    </LegalPage>
  );
}
