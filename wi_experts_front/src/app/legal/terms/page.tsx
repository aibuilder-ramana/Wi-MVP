import { LegalPage } from "@/components/LegalPage";

export const metadata = { title: "Wi Experts · Terms" };

export default function TermsPage() {
  return (
    <LegalPage title="Terms of use">
      <p>
        Wi Experts is a service that lets people talk to professionals about things they need help with.
        Experts are independent: they are not employees of Wi, and they choose what they offer, when,
        and at what price.
      </p>
      <p>
        Your profile is shown to potential clients so they can decide whether to book a consultation.
        Keep the information in your profile accurate. You are responsible for the advice you give and
        for the registrations or qualifications you say you have.
      </p>
      <p>
        You can stop using Wi Experts and delete your expert profile at any time. Deleting your expert
        profile removes it from the service; your Wi account is handled separately.
      </p>
      <p>
        We may update these terms. If a change is material, we will ask you to accept the new version
        before you continue using the service.
      </p>
    </LegalPage>
  );
}
