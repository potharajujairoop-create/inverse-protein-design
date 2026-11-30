import { createBrowserRouter, Navigate } from 'react-router-dom';
import AppShell from '@/components/layout/AppShell';
import DashboardPage from '@/pages/DashboardPage';
import StructureIntakePage from '@/pages/StructureIntakePage';
import GenerationPage from '@/pages/GenerationPage';
import CandidatesPage from '@/pages/CandidatesPage';
import PropertiesPage from '@/pages/PropertiesPage';
import RankingPage from '@/pages/RankingPage';
import StructuralEvaluationPage from '@/pages/StructuralEvaluationPage';
import SettingsPage from '@/pages/SettingsPage';

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppShell />,
    children: [
      {
        index: true,
        element: <DashboardPage />,
      },
      {
        path: 'structure',
        element: <StructureIntakePage />,
      },
      {
        path: 'generation',
        element: <GenerationPage />,
      },
      {
        path: 'candidates',
        element: <CandidatesPage />,
      },
      {
        path: 'properties',
        element: <PropertiesPage />,
      },
      {
        path: 'ranking',
        element: <RankingPage />,
      },
      {
        path: 'structural',
        element: <StructuralEvaluationPage />,
      },
      {
        path: 'structural-evaluation',
        element: <StructuralEvaluationPage />,
      },
      {
        path: 'settings',
        element: <SettingsPage />,
      },
      {
        path: '*',
        element: <Navigate to="/" replace />,
      },
    ],
  },
]);

export default router;
