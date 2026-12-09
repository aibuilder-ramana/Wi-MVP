"use client";
// Placeholder until N07 builds the consultation page.
import { useRouter } from "next/navigation";
import { CalendarIcon, InfoCard, Screen, ScreenHeader } from "@/components/ui";

export default function Consultation() {
  const router = useRouter();
  return (
    <Screen
      header={
        <ScreenHeader
          label="Consultation"
          logo={false}
          onBack={() => router.push("/calendar")}
          backLabel="Back to Calendar"
        />
      }
    >
      <InfoCard icon={<CalendarIcon />}>The consultation page is coming next.</InfoCard>
    </Screen>
  );
}
