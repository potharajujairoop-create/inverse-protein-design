import { formatTelemetryCount } from '../features/dashboard/DashboardKpiGrid';
import { isSidebarItemActive } from '../components/layout/Sidebar';
import {
  formatPropertyBatchCountSummary,
  formatImportedCountSummary,
} from '../features/structural/CandidateLeaderboardCard';
import { buildStructuralContextUrl } from '../pages/StructuralEvaluationPage';
import { resolveSettingsHealthStatus } from '../pages/SettingsPage';
import { resolveHeaderHealthPresentation } from '../components/layout/Header';
import { resolveDashboardHealthPresentation } from '../pages/DashboardPage';

function assert(cond: boolean, msg: string) {
  if (!cond) {
    throw new Error(`ASSERTION FAILED: ${msg}`);
  }
}

function runTests() {
  let passed = 0;

  // -------------------------------------------------------------------------
  // Correction B: Dashboard Telemetry Null Guard (formatTelemetryCount)
  // -------------------------------------------------------------------------
  assert(formatTelemetryCount(1245) === '1,245', 'Normal numeric count formats cleanly');
  passed += 1;
  assert(formatTelemetryCount(0) === '0', 'Valid zero count preserves 0');
  passed += 1;
  assert(formatTelemetryCount(undefined) === null, 'Missing/undefined telemetry returns null');
  passed += 1;
  assert(formatTelemetryCount(null) === null, 'Null telemetry returns null');
  passed += 1;
  assert(formatTelemetryCount(Number.NaN) === null, 'NaN telemetry returns null');
  passed += 1;
  assert(formatTelemetryCount('42') === null, 'Unexpected non-numeric value returns null');
  passed += 1;

  // -------------------------------------------------------------------------
  // Correction D: Structural Evaluation Alias Sidebar State (isSidebarItemActive)
  // -------------------------------------------------------------------------
  assert(isSidebarItemActive('/structural', '/structural'), '/structural highlights Structural Evaluation');
  passed += 1;
  assert(
    isSidebarItemActive('/structural', '/structural-evaluation'),
    '/structural-evaluation alias highlights Structural Evaluation'
  );
  passed += 1;
  assert(
    !isSidebarItemActive('/ranking', '/structural-evaluation'),
    '/ranking is NOT active on /structural-evaluation'
  );
  passed += 1;
  assert(isSidebarItemActive('/dashboard', '/dashboard'), '/dashboard matches /dashboard');
  passed += 1;

  // -------------------------------------------------------------------------
  // Correction E: Property Summary & Imported Counts Null Guards
  // -------------------------------------------------------------------------
  assert(
    formatPropertyBatchCountSummary(3, 1, 5) === '4/5 Loaded',
    'Both counts present sums accurately'
  );
  passed += 1;
  assert(
    formatPropertyBatchCountSummary(undefined, 1, 5) === null,
    'Missing completed count prevents NaN'
  );
  passed += 1;
  assert(
    formatPropertyBatchCountSummary(3, undefined, 5) === null,
    'Missing partial count prevents NaN'
  );
  passed += 1;
  assert(
    formatPropertyBatchCountSummary(undefined, undefined, undefined) === null,
    'All counts missing returns null'
  );
  passed += 1;
  assert(
    formatPropertyBatchCountSummary(0, 0, 0) === '0/0 Loaded',
    'Valid zero property counts preserved'
  );
  passed += 1;
  assert(
    formatPropertyBatchCountSummary(Number.NaN, 0, 4) === null &&
      formatPropertyBatchCountSummary(-1, 0, 4) === null,
    'Invalid NaN or negative counts rejected'
  );
  passed += 1;
  assert(
    formatImportedCountSummary(0, 3) === '0/3 Imported' &&
      formatImportedCountSummary(undefined, 3) === null,
    'Imported count preserves zero and guards undefined'
  );
  passed += 1;

  // -------------------------------------------------------------------------
  // Correction F: Preserve Selected Ranking Profile to /ranking
  // -------------------------------------------------------------------------
  assert(
    buildStructuralContextUrl('/ranking', 'gen_42', 'profile_a_biophysical') ===
      '/ranking?generation_id=gen_42&profile_id=profile_a_biophysical',
    'Preserves Profile A in /ranking URL'
  );
  passed += 1;
  assert(
    buildStructuralContextUrl('/ranking', 'gen_42', 'profile_b_structural') ===
      '/ranking?generation_id=gen_42&profile_id=profile_b_structural',
    'Preserves Profile B in /ranking URL'
  );
  passed += 1;
  assert(
    buildStructuralContextUrl('/ranking', 'gen_42', 'profile_c_combined') ===
      '/ranking?generation_id=gen_42&profile_id=profile_c_combined',
    'Preserves Profile C in /ranking URL'
  );
  passed += 1;
  assert(
    buildStructuralContextUrl('/ranking', 'gen_42', 'invalid_profile_xyz') ===
      '/ranking?generation_id=gen_42',
    'Invalid profile selection omitted gracefully so destination uses default'
  );
  passed += 1;
  assert(
    buildStructuralContextUrl('/ranking', 'gen_42', undefined) ===
      '/ranking?generation_id=gen_42',
    'Missing profile omits profile_id gracefully'
  );
  passed += 1;

  // -------------------------------------------------------------------------
  // Correction G: Settings Health Status Resolution
  // -------------------------------------------------------------------------
  const checking = resolveSettingsHealthStatus({ isLoading: true, isError: false });
  assert(checking.state === 'checking' && checking.label === 'Checking...', 'Loading state shows Checking...');
  passed += 1;

  const onlineVersioned = resolveSettingsHealthStatus({
    health: { status: 'ok', service: 'api', version: '2.1.0' },
    isLoading: false,
    isError: false,
  });
  assert(
    onlineVersioned.state === 'online' && onlineVersioned.label === 'API Online (v2.1.0)',
    'Online state displays version cleanly'
  );
  passed += 1;

  const onlineNoVersion = resolveSettingsHealthStatus({
    health: { status: 'ok', service: 'api', version: '' },
    isLoading: false,
    isError: false,
  });
  assert(
    onlineNoVersion.state === 'online' && onlineNoVersion.label === 'API Online' && !onlineNoVersion.label.includes('undefined'),
    'Online state without version omits version without vundefined'
  );
  passed += 1;

  const offlineErr = resolveSettingsHealthStatus({
    health: undefined,
    isLoading: false,
    isError: true,
  });
  assert(
    offlineErr.state === 'offline' && offlineErr.label === 'API Offline',
    'Error state renders API Offline instead of Checking...'
  );
  passed += 1;

  // -------------------------------------------------------------------------
  // Stage 2E-3: Header Health Status Presentation (resolveHeaderHealthPresentation)
  // -------------------------------------------------------------------------
  const hdrLoading = resolveHeaderHealthPresentation({ isLoading: true, isError: false });
  assert(
    hdrLoading.state === 'loading' && hdrLoading.label === 'Checking API...',
    'Header loading state preserved'
  );
  passed += 1;

  const hdrValidVersion = resolveHeaderHealthPresentation({
    health: { status: 'ok', service: 'proteonova', version: '2.0.0' },
    isLoading: false,
    isError: false,
  });
  assert(
    hdrValidVersion.state === 'online' &&
      hdrValidVersion.label === 'API Online (v2.0.0)' &&
      hdrValidVersion.title === 'Connected to proteonova v2.0.0',
    'Header valid version renders API Online (v2.0.0)'
  );
  passed += 1;

  const hdrMissingVersion = resolveHeaderHealthPresentation({
    health: { status: 'ok', service: 'proteonova' },
    isLoading: false,
    isError: false,
  });
  assert(
    hdrMissingVersion.state === 'online' &&
      hdrMissingVersion.label === 'API Online' &&
      !hdrMissingVersion.title.includes('undefined'),
    'Header missing version renders API Online'
  );
  passed += 1;

  const hdrUndefinedVersion = resolveHeaderHealthPresentation({
    health: { status: 'ok', service: 'proteonova', version: undefined },
    isLoading: false,
    isError: false,
  });
  assert(
    hdrUndefinedVersion.state === 'online' && hdrUndefinedVersion.label === 'API Online',
    'Header undefined version renders API Online'
  );
  passed += 1;

  const hdrNullVersion = resolveHeaderHealthPresentation({
    health: { status: 'ok', service: 'proteonova', version: null },
    isLoading: false,
    isError: false,
  });
  assert(
    hdrNullVersion.state === 'online' &&
      hdrNullVersion.label === 'API Online' &&
      !hdrNullVersion.label.includes('null'),
    'Header null version renders API Online'
  );
  passed += 1;

  const hdrEmptyVersion = resolveHeaderHealthPresentation({
    health: { status: 'ok', service: 'proteonova', version: '   ' },
    isLoading: false,
    isError: false,
  });
  assert(
    hdrEmptyVersion.state === 'online' && hdrEmptyVersion.label === 'API Online',
    'Header empty/whitespace version renders API Online'
  );
  passed += 1;

  const hdrOffline = resolveHeaderHealthPresentation({
    health: undefined,
    isLoading: false,
    isError: true,
  });
  assert(
    hdrOffline.state === 'offline' && hdrOffline.label === 'Backend Offline',
    'Header offline/error state preserved'
  );
  passed += 1;

  // -------------------------------------------------------------------------
  // Stage 2E-5: Dashboard Health Status Presentation (resolveDashboardHealthPresentation)
  // -------------------------------------------------------------------------
  const dashLoading = resolveDashboardHealthPresentation({ isLoading: true, isError: false });
  assert(
    dashLoading.state === 'loading' && dashLoading.label === 'Checking Service...',
    'Dashboard loading state renders Checking Service...'
  );
  passed += 1;

  const dashValidVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api', version: '2.0.0' },
    isLoading: false,
    isError: false,
  });
  assert(
    dashValidVersion.state === 'online' && dashValidVersion.label === 'proteonova-api • v2.0.0',
    'Dashboard valid version renders proteonova-api • v2.0.0'
  );
  passed += 1;

  const dashAbsentVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api' },
    isLoading: false,
    isError: false,
  });
  assert(
    dashAbsentVersion.state === 'online' && dashAbsentVersion.label === 'proteonova-api',
    'Dashboard absent version renders exact service name without vundefined'
  );
  passed += 1;

  const dashUndefinedVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api', version: undefined },
    isLoading: false,
    isError: false,
  });
  assert(
    dashUndefinedVersion.state === 'online' && dashUndefinedVersion.label === 'proteonova-api',
    'Dashboard undefined version renders exact service name'
  );
  passed += 1;

  const dashNullVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api', version: null },
    isLoading: false,
    isError: false,
  });
  assert(
    dashNullVersion.state === 'online' && dashNullVersion.label === 'proteonova-api',
    'Dashboard null version renders exact service name'
  );
  passed += 1;

  const dashEmptyVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api', version: '' },
    isLoading: false,
    isError: false,
  });
  assert(
    dashEmptyVersion.state === 'online' && dashEmptyVersion.label === 'proteonova-api',
    'Dashboard empty version renders exact service name'
  );
  passed += 1;

  const dashWhitespaceVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api', version: '   ' },
    isLoading: false,
    isError: false,
  });
  assert(
    dashWhitespaceVersion.state === 'online' && dashWhitespaceVersion.label === 'proteonova-api',
    'Dashboard whitespace-only version renders exact service name'
  );
  passed += 1;

  const dashMissingService = resolveDashboardHealthPresentation({
    health: { status: 'ok', version: '2.0.0' },
    isLoading: false,
    isError: false,
  });
  assert(
    dashMissingService.state === 'online' && dashMissingService.label === 'ProteoNova API • v2.0.0',
    'Dashboard missing service falls back to ProteoNova API while keeping version'
  );
  passed += 1;

  const dashBlankServiceNoVersion = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: '  ', version: null },
    isLoading: false,
    isError: false,
  });
  assert(
    dashBlankServiceNoVersion.state === 'online' &&
      dashBlankServiceNoVersion.label === 'ProteoNova API',
    'Dashboard blank service without version falls back cleanly to ProteoNova API'
  );
  passed += 1;

  const dashOffline = resolveDashboardHealthPresentation({
    health: { status: 'ok', service: 'proteonova-api', version: '2.0.0' },
    isLoading: false,
    isError: true,
  });
  assert(
    dashOffline.state === 'offline' && dashOffline.label === 'Service Offline',
    'Dashboard failed health request preserves Service Offline presentation'
  );
  passed += 1;

  console.log(`\n=== Stage 2E-2 Integration Hardening Tests: ${passed} Passed, 0 Failed ===`);
}

runTests();
