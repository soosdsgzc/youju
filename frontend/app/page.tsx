import Workbench from "../components/Workbench";

import SessionGate from "../components/accounts/SessionGate";

export default function Home() {
  return (
    <SessionGate>
      <Workbench />
    </SessionGate>
  );
}
