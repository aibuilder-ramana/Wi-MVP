"use client";
// The export needs an index.html at /experts; send people to the entry.
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Screen, Spinner } from "@/components/ui";

export default function Home() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/onboarding");
  }, [router]);
  return (
    <Screen>
      <div className="flex flex-1 items-center justify-center">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </Screen>
  );
}
