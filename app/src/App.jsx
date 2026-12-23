import React, { lazy, Suspense, useEffect } from "react";
import {
  BrowserRouter as Router,
  Routes,
  Route,
  Navigate,
  useLocation,
} from "react-router-dom";
import { motion, AnimatePresence, MotionConfig } from "framer-motion";
import Navbar from "./components/Navbar";
import { ThemeProvider } from "./components/Concourse";
import LandingPage from "./pages/LandingPage";
import Login from "./pages/Login";
import Register from "./pages/Register";
import { ForgotPassword, ResetPassword } from "./pages/PasswordReset";
import Legal from "./pages/Legal";
// Dashboards load on demand so the landing and auth pages ship without them.
const CandidateDashboard = lazy(() => import("./pages/CandidateDashboard"));
const RecruiterDashboard = lazy(() => import("./pages/RecruiterDashboard"));
const Account = lazy(() => import("./pages/Account"));

// The stored sign-in, read straight away: local storage needs no waiting, and the server checks every request anyway.
const storedUser = () => {
  try {
    return localStorage.getItem("token") && JSON.parse(localStorage.getItem("user"));
  } catch {
    localStorage.removeItem("token"); // a damaged entry counts as signed out
    localStorage.removeItem("user");
    return null;
  }
};

const ProtectedRoute = ({ children, allowedRole }) => {
  const user = storedUser();
  const { hash } = useLocation();
  if (!user) return <Navigate to={`/login${hash}`} replace />; // an email's link to #tracker still works after signing in
  if (allowedRole && user.role !== allowedRole) return <Navigate to={user.role === "recruiter" ? "/recruiter" : "/candidate"} replace />;
  return children;
};

const HOME_TITLE = document.title;
const TITLES = {
  "/login": "Sign in", "/register": "Create account", "/forgot-password": "Reset password", "/reset-password": "New password",
  "/confirm-sign-up": "Choose a password", "/terms": "Terms of Service", "/privacy": "Privacy Policy", "/account": "Account",
  "/candidate": "Dashboard", "/recruiter": "Recruiter dashboard",
};

// Anything that breaks while drawing a page shows this instead of an empty white screen.
class ErrorScreen extends React.Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="cc-panel cc-empty" role="alert" style={{ maxWidth: 520, margin: "12vh auto" }}>
        <h1 style={{ fontSize: "var(--fs-xl)", margin: "0 0 8px" }}>Something went wrong on this page</h1>
        <p style={{ margin: "0 0 20px" }}>Your saved work is safe. Reload the page to carry on.</p>
        <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>Reload</button>
      </div>
    );
  }
}

// Animated routes wrapper
function AnimatedRoutes() {
  const location = useLocation();
  useEffect(() => {
    const title = TITLES[location.pathname];
    document.title = title ? `${title} - IntelliHire` : HOME_TITLE;
  }, [location.pathname]);

  return (
    // the new page starts at its top, between the two fades so the old one does not jump
    <AnimatePresence mode="wait" onExitComplete={() => window.scrollTo({ top: 0, behavior: "instant" })}>
      <motion.div
        key={location.pathname}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 0.2 }}
      >
        {/* inside the page's own wrapper, so going to another page also leaves the error behind */}
        <ErrorScreen>
        <Suspense fallback={null}>
        <Routes location={location}>
          {/* Public Routes */}
          <Route path="/" element={<LandingPage />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/confirm-sign-up" element={<ResetPassword signUp />} />
          <Route path="/terms" element={<Legal doc="terms" />} />
          <Route path="/privacy" element={<Legal doc="privacy" />} />
          <Route path="/grievance" element={<Navigate to="/privacy#grievance" replace />} />

          {/* Protected Routes */}
          <Route path="/account" element={<ProtectedRoute><Account /></ProtectedRoute>} />
          <Route
            path="/candidate"
            element={
              <ProtectedRoute allowedRole="candidate">
                <CandidateDashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/recruiter"
            element={
              <ProtectedRoute allowedRole="recruiter">
                <RecruiterDashboard />
              </ProtectedRoute>
            }
          />

          {/* Fallback */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </Suspense>
        </ErrorScreen>
      </motion.div>
    </AnimatePresence>
  );
}

function App() {
  return (
    <MotionConfig reducedMotion="user">
      <Router>
        <ThemeProvider>
        <div className="app">
          <Navbar />
          <main className="main-content">
            <AnimatedRoutes />
          </main>
        </div>
        </ThemeProvider>
      </Router>
    </MotionConfig>
  );
}

export default App;
