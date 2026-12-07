import { Navigate, Route, Routes } from 'react-router-dom'
import { FarmerLayout, StaffLayout } from './components/Layout'
import { Spinner } from './components/ui'
import { isStaff, useAuth } from './lib/auth'
import { LoginPage, RegisterPage } from './pages/Auth'
import { AnimalDetailPage } from './pages/farmer/AnimalDetail'
import { AnimalsPage, NewAnimalPage } from './pages/farmer/Animals'
import { EnvironmentPage } from './pages/farmer/EnvironmentPage'
import { EditFarmPage, FarmsPage, NewFarmPage } from './pages/farmer/Farms'
import { HealthCheckPage, ObservationPage } from './pages/farmer/HealthCheck'
import { HomePage } from './pages/farmer/Home'
import { FarmerCasePage, InsuranceListPage, NewCasePage } from './pages/farmer/Insurance'
import { MorePage, NotificationsPage, SettingsPage } from './pages/farmer/More'
import { RecordPage } from './pages/farmer/Record'
import { RecordingResultPage } from './pages/farmer/RecordingResult'
import { useEffect } from 'react'
import { startAutoResume } from './lib/uploadManager'
import {
  StaffAnimal, StaffAudit, StaffCaseReview, StaffCases, StaffDashboard, StaffFarm, StaffFarms, StaffFlags, StaffJobs,
} from './pages/staff/Staff'
import { StaffPrivacy } from './pages/staff/StaffPrivacy'

export default function App() {
  const { user, loading } = useAuth()
  useEffect(() => !user || isStaff(user) ? undefined : startAutoResume(user.id), [user?.id])
  if (loading) return <Spinner />
  if (!user) {
    return (
      <Routes>
        <Route path="/register" element={<RegisterPage />} />
        <Route path="*" element={<LoginPage />} />
      </Routes>
    )
  }
  if (isStaff(user)) {
    return (
      <Routes>
        <Route element={<StaffLayout />}>
          <Route path="/staff" element={<StaffDashboard />} />
          <Route path="/staff/cases" element={<StaffCases />} />
          <Route path="/staff/cases/:id" element={<StaffCaseReview />} />
          <Route path="/staff/flags" element={<StaffFlags />} />
          <Route path="/staff/farms" element={<StaffFarms />} />
          <Route path="/staff/farms/:id" element={<StaffFarm />} />
          <Route path="/staff/animals/:id" element={<StaffAnimal />} />
          <Route path="/staff/audit" element={<StaffAudit />} />
          <Route path="/staff/jobs" element={<StaffJobs />} />
          <Route path="/staff/privacy" element={<StaffPrivacy />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="*" element={<Navigate to="/staff" replace />} />
        </Route>
      </Routes>
    )
  }
  return (
    <Routes>
      <Route element={<FarmerLayout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/animals" element={<AnimalsPage />} />
        <Route path="/animals/new" element={<NewAnimalPage />} />
        <Route path="/animals/:id" element={<AnimalDetailPage />} />
        <Route path="/record" element={<RecordPage />} />
        <Route path="/recordings/:id" element={<RecordingResultPage />} />
        <Route path="/health-check" element={<HealthCheckPage />} />
        <Route path="/health-check/:animalId" element={<HealthCheckPage />} />
        <Route path="/observations/:id" element={<ObservationPage />} />
        <Route path="/environment" element={<EnvironmentPage />} />
        <Route path="/farms" element={<FarmsPage />} />
        <Route path="/farms/new" element={<NewFarmPage />} />
        <Route path="/farms/:id/edit" element={<EditFarmPage />} />
        <Route path="/insurance" element={<InsuranceListPage />} />
        <Route path="/insurance/new" element={<NewCasePage />} />
        <Route path="/insurance/:id" element={<FarmerCasePage />} />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/more" element={<MorePage />} />
        <Route path="/settings" element={<SettingsPage />} />
        {/* Signing in re-renders this tree while the address is still /register; send a new farmer to farm setup
            deterministically instead of racing RegisterPage's own navigation against the catch-all below. */}
        <Route path="/register" element={<Navigate to="/farms/new?first=1" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
