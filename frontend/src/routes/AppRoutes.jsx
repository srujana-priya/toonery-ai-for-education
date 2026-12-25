import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.js";
import ProtectedRoute from "./ProtectedRoute.jsx";
import AppLayout from "../layouts/AppLayout.jsx";
import LoginPage from "../pages/LoginPage.jsx";
import RegisterPage from "../pages/RegisterPage.jsx";
import DashboardPage from "../pages/DashboardPage.jsx";
import CoursesPage from "../pages/CoursesPage.jsx";
import CourseDetailPage from "../pages/CourseDetailPage.jsx";
import LearningPathPage from "../pages/LearningPathPage.jsx";
import LessonPage from "../pages/LessonPage.jsx";
import VideoPage from "../pages/VideoPage.jsx";
import AssessmentPage from "../pages/AssessmentPage.jsx";
import ResultsPage from "../pages/ResultsPage.jsx";
import AssessmentHistoryPage from "../pages/AssessmentHistoryPage.jsx";
import KnowledgePage from "../pages/KnowledgePage.jsx";
import ProgressPage from "../pages/ProgressPage.jsx";
import HistoryPage from "../pages/HistoryPage.jsx";
import RecommendationsPage from "../pages/RecommendationsPage.jsx";
import CreateLessonPage from "../pages/CreateLessonPage.jsx";

function AuthEntry({ children }) {
  const { isAuthenticated, isLoading } = useAuth();
  if (isLoading) return <main className="page-shell"><p role="status">Checking your session…</p></main>;
  return isAuthenticated ? <Navigate to="/app/dashboard" replace /> : children;
}

export default function AppRoutes() {
  return <Routes>
    <Route path="/" element={<Navigate to="/app/dashboard" replace />} />
    <Route path="/login" element={<AuthEntry><LoginPage /></AuthEntry>} />
    <Route path="/register" element={<AuthEntry><RegisterPage /></AuthEntry>} />
    <Route element={<ProtectedRoute />}><Route path="/app" element={<AppLayout />}>
      <Route index element={<Navigate to="dashboard" replace />} />
      <Route path="dashboard" element={<DashboardPage />} />
      <Route path="lessons/new" element={<CreateLessonPage />} />
      <Route path="courses" element={<CoursesPage />} />
      <Route path="courses/:courseId" element={<CourseDetailPage />} />
      <Route path="learning-paths/:learningPathId" element={<LearningPathPage />} />
      <Route path="lessons/:lessonId" element={<LessonPage />} />
      <Route path="lessons/:lessonId/video" element={<VideoPage />} />
      <Route path="lessons/:lessonId/assessment" element={<AssessmentPage />} />
      <Route path="attempts/:attemptId" element={<ResultsPage />} />
      <Route path="assessments/history" element={<AssessmentHistoryPage />} />
      <Route path="knowledge" element={<KnowledgePage />} />
      <Route path="progress" element={<ProgressPage />} />
      <Route path="history" element={<HistoryPage />} />
      <Route path="recommendations" element={<RecommendationsPage />} />
    </Route></Route>
    <Route path="*" element={<main className="page-shell"><h1>Page not found</h1><a href="/app/dashboard">Return to WH</a></main>} />
  </Routes>;
}
