// Accounts mode (X2 part 2): the only module that imports the Firebase SDK.
// App.jsx loads it with import() only when /api/config says "accounts", so
// Vite puts it in its own chunk and a Viewing-as visitor never downloads it.
// Modular imports from firebase/app and firebase/auth only.

import { initializeApp } from "firebase/app";
import {
  GoogleAuthProvider,
  connectAuthEmulator,
  createUserWithEmailAndPassword,
  getAuth,
  onAuthStateChanged,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut,
} from "firebase/auth";

let started = null;

/** config: /api/config's answer ({ firebase: {apiKey, authDomain, projectId},
 *  auth_emulator? }). Started once per page (React's StrictMode runs effects
 *  twice, and Firebase refuses a second app with the same name). */
export function startAuth(config) {
  if (started) return started;
  const app = initializeApp(config.firebase);
  const auth = getAuth(app);
  if (config.auth_emulator) connectAuthEmulator(auth, config.auth_emulator, { disableWarnings: true });
  started = {
    onChange: (callback) => onAuthStateChanged(auth, callback),
    token: (force) => (auth.currentUser ? auth.currentUser.getIdToken(force) : Promise.resolve(null)),
    google: () => signInWithPopup(auth, new GoogleAuthProvider()),
    signIn: (email, password) => signInWithEmailAndPassword(auth, email, password),
    createAccount: (email, password) => createUserWithEmailAndPassword(auth, email, password),
    signOut: () => signOut(auth),
  };
  return started;
}
