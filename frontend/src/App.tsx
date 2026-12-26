import React from "react";
import { RouterProvider } from "react-router-dom";
import { RouteErrorBoundary } from "./components/feedback/FeedbackStates";
import { router } from "./app/router";
import { AuthProvider } from "./context/AuthContext";

export const App: React.FC = () => (
  <RouteErrorBoundary>
    <AuthProvider>
      <RouterProvider router={router} future={{ v7_startTransition: true }} />
    </AuthProvider>
  </RouteErrorBoundary>
);

export default App;
