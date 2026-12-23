import { useEffect, useState } from "react";
import { currentUser, logout, setUnauthorizedHandler } from "./api";
import type { User } from "./api";
import Login from "./components/Login";
import Workspace from "./components/Workspace";

export default function App() {
  // undefined while checking the session, null when signed out
  const [user, setUser] = useState<User | null | undefined>(undefined);

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null)); // any 401 from the api returns to the login screen
    currentUser()
      .then(setUser)
      .catch(() => setUser(null));
  }, []);

  if (user === undefined) return null;
  if (user === null) return <Login onSignedIn={setUser} />;
  return (
    <Workspace
      email={user.email}
      onLogout={async () => {
        await logout();
        setUser(null);
      }}
    />
  );
}
