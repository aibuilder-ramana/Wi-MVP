"use client";
// A tab of the expert area hidden in v2 (D42): header + the four-tab bar +
// ComingSoon, with no feature API calls and no realtime stream.
import type { ReactNode } from "react";
import { ComingSoon, Screen, ScreenHeader } from "@/components/ui";
import { AppTabBar, type TabId } from "./AppTabBar";

export function ComingSoonTab({ title, active, icon }: { title: string; active: TabId; icon: ReactNode }) {
  return (
    <Screen header={<ScreenHeader label={title} logo={false} />} nav={<AppTabBar active={active} />}>
      <ComingSoon icon={icon} title={title} />
    </Screen>
  );
}
