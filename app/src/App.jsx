import React, { lazy, Suspense } from "react";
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
  if (!user) return <Navigate to="/login" replace />;
  if (allowedRole && user.role !== allowedRole) return <Navigate to="/" replace />;
  return children;
};

// Animated routes wrapper
function AnimatedRoutes() {
  const location = useLocation();

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={location.pathname}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 0.2 }}
      >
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
