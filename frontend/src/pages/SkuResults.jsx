import React, { useEffect, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, MenuItem, Stack, TextField } from '@mui/material';
import { ArrowBack } from '@mui/icons-material';
import { useSnackbar } from 'notistack';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { PageContainer } from '../components/common/PageContainer';
import { PageHeader } from '../components/common/PageHeader';
import { CompletedJobsTable } from '../components/skuResults/CompletedJobsTable';
import { ExportCsvMenu } from '../components/skuResults/ExportCsvMenu';
import { ProcessedSkusTable } from '../components/skuResults/ProcessedSkusTable';
import { SkuDetailDrawer } from '../components/skuResults/SkuDetailDrawer';
import { useJobDetail } from '../hooks/useJobDetail';
import { useJobs } from '../hooks/useJobs';
import { useSkuResults } from '../hooks/useSkuResults';
import { DOMAINS } from '../utils/constants';

export default function SkuResults() {
  const { enqueueSnackbar } = useSnackbar();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigatedJobId = location.state?.jobId;
  const urlJobId = searchParams.get('jobId');

  const [selectedJob, setSelectedJob] = useState(null);
  const [domainFilter, setDomainFilter] = useState('all');
  const [sheetFilter, setSheetFilter] = useState('');
  const [taskFilter, setTaskFilter] = useState('all');
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(10);

  const [selectedSku, setSelectedSku] = useState(null);
  const [rerunJob, setRerunJob] = useState(null);

  const [skuPage, setSkuPage] = useState(0);
  const [skuRowsPerPage, setSkuRowsPerPage] = useState(50);
  const [skuSearch, setSkuSearch] = useState('');
  const [skuBasicTypeFilter, setSkuBasicTypeFilter] = useState('');
  const [skuGenericKeywordsFilter, setSkuGenericKeywordsFilter] = useState('');
  const [skuSourceFilter, setSkuSourceFilter] = useState('all');

  useEffect(() => {
    setSkuPage(0);
    setSkuSearch('');
    setSkuBasicTypeFilter('');
    setSkuGenericKeywordsFilter('');
    setSkuSourceFilter('all');
  }, [selectedJob]);

  const {
    jobs,
    totalJobs,
    isLoading: isLoadingJobs,
    isError: isErrorJobs,
    error: errorJobs,
    refetch: refetchJobs,
  } = useJobs({
    page,
    limit: rowsPerPage,
    status: 'completed',
    domain: domainFilter,
    type: taskFilter,
    sheetName: sheetFilter,
    queryKeyPrefix: 'jobs_processed',
  });

  const { job: deepLinkedJob } = useJobDetail({
    jobId: urlJobId,
    open: Boolean(urlJobId && !selectedJob),
  });

  const selectJobWithUrl = (job) => {
    setSelectedJob(job);
    if (job?.id != null) {
      setSearchParams({ jobId: String(job.id) });
    }
  };

  useEffect(() => {
    const targetId = navigatedJobId || urlJobId;
    if (!targetId) {
      if (selectedJob) setSelectedJob(null);
      return;
    }
    const matched =
      jobs?.find((j) => String(j.id) === String(targetId)) ||
      (deepLinkedJob && String(deepLinkedJob.id) === String(targetId) ? deepLinkedJob : null);
    if (matched) {
      if (matched.status !== 'completed') {
        setRerunJob(matched);
      } else if (String(selectedJob?.id) !== String(matched.id)) {
        setSelectedJob(matched);
      }
      if (navigatedJobId) {
        setSearchParams({ jobId: String(matched.id) }, { replace: true });
      }
    }
  }, [navigatedJobId, urlJobId, jobs, deepLinkedJob, selectedJob, setSearchParams]);

  const {
    skus,
    totalSkus,
    isLoadingSkus,
    isErrorSkus,
    errorSkus,
    refetchSkus,
    isExporting,
    exportRows,
    rerunIncompleteJob,
  } = useSkuResults({
      selectedJob,
      page: skuPage,
      rowsPerPage: skuRowsPerPage,
      skuSearch,
      skuBasicTypeFilter,
      skuGenericKeywordsFilter,
      skuSourceFilter,
    });

  const hasSkuFilters = Boolean(
    skuSearch || skuBasicTypeFilter || skuGenericKeywordsFilter || skuSourceFilter !== 'all'
  );

  const clearSkuFilters = () => {
    setSkuSearch('');
    setSkuBasicTypeFilter('');
    setSkuGenericKeywordsFilter('');
    setSkuSourceFilter('all');
    setSkuPage(0);
  };

  if (!selectedJob) {
    return (
      <PageContainer>
        <PageHeader title="SKU Results" subtitle="Select a job to view its SKU results." />

        <Card sx={{ p: 2, mb: 3 }}>
          <Stack direction={{ xs: 'column', md: 'row' }} spacing={2} alignItems={{ md: 'center' }} flexWrap="wrap">
            <TextField
              size="small"
              label="Sheet Name"
              value={sheetFilter}
              onChange={(e) => {
                setSheetFilter(e.target.value);
                setPage(0);
              }}
              sx={{ width: { xs: '100%', sm: 200 } }}
              placeholder="Search sheets..."
            />
            <TextField
              select
              size="small"
              label="Domain"
              value={domainFilter}
              onChange={(e) => {
                setDomainFilter(e.target.value);
                setPage(0);
              }}
              sx={{ width: { xs: '100%', sm: 160 } }}
            >
              <MenuItem value="all">All domains</MenuItem>
              {DOMAINS.map((d) => (
                <MenuItem key={d} value={d} sx={{ textTransform: 'capitalize' }}>
                  {d}
                </MenuItem>
              ))}
            </TextField>
            <TextField
              select
              size="small"
              label="Task"
              value={taskFilter}
              onChange={(e) => {
                setTaskFilter(e.target.value);
                setPage(0);
              }}
              sx={{ width: { xs: '100%', sm: 160 } }}
            >
              <MenuItem value="all">All tasks</MenuItem>
              <MenuItem value="matcher">Matcher</MenuItem>
              <MenuItem value="classifier">Classifier</MenuItem>
              <MenuItem value="pipeline">Pipeline</MenuItem>
            </TextField>
          </Stack>
        </Card>

        {isErrorJobs && (
          <Alert
            severity="error"
            sx={{ mb: 2 }}
            action={
              <Button color="inherit" size="small" onClick={() => refetchJobs()}>
                Retry
              </Button>
            }
          >
            {errorJobs?.message || 'Failed to load completed jobs.'}
          </Alert>
        )}

        <CompletedJobsTable
          jobs={jobs}
          totalJobs={totalJobs}
          isLoading={isLoadingJobs}
          hasActiveFilters={Boolean(sheetFilter || domainFilter !== 'all' || taskFilter !== 'all')}
          page={page}
          rowsPerPage={rowsPerPage}
          onSelectJob={selectJobWithUrl}
          onResetFilters={() => {
            setSheetFilter('');
            setDomainFilter('all');
            setTaskFilter('all');
            setPage(0);
          }}
          onNavigateProcess={() => navigate('/process-skus')}
          onPageChange={(e, newPage) => setPage(newPage)}
          onRowsPerPageChange={(e) => {
            setRowsPerPage(Number.parseInt(e.target.value, 10));
            setPage(0);
          }}
        />
      </PageContainer>
    );
  }

  return (
    <PageContainer>
      <Button
        startIcon={<ArrowBack sx={{ fontSize: 16 }} />}
        onClick={() => {
          setSelectedJob(null);
          setSearchParams({});
        }}
        sx={{ mb: 2 }}
        color="inherit"
      >
        Back to SKU Results
      </Button>
      <PageHeader
        title={selectedJob.target_sheet || selectedJob.sheet_name || `Job ${selectedJob.id}`}
        subtitle={`Domain: ${selectedJob.domain} | Total SKUs: ${selectedJob.total_items}`}
        actions={<ExportCsvMenu onExport={exportRows} isExporting={isExporting} />}
      />

      <Card sx={{ p: 2, mb: 3 }}>
        <Stack
          direction={{ xs: 'column', md: 'row' }}
          spacing={2}
          alignItems={{ md: 'center' }}
          flexWrap="wrap"
          useFlexGap
        >
          <TextField
            size="small"
            label="Search SKU Name"
            value={skuSearch}
            onChange={(e) => {
              setSkuSearch(e.target.value);
              setSkuPage(0);
            }}
            sx={{ width: { xs: '100%', sm: 220 } }}
            placeholder="Search SKU name..."
          />
          <TextField
            size="small"
            label="Basic Type"
            value={skuBasicTypeFilter}
            onChange={(e) => {
              setSkuBasicTypeFilter(e.target.value);
              setSkuPage(0);
            }}
            sx={{ width: { xs: '100%', sm: 180 } }}
            placeholder="Filter Basic Type..."
          />
          <TextField
            size="small"
            label="Generic Keywords"
            value={skuGenericKeywordsFilter}
            onChange={(e) => {
              setSkuGenericKeywordsFilter(e.target.value);
              setSkuPage(0);
            }}
            sx={{ width: { xs: '100%', sm: 180 } }}
            placeholder="Filter Generic Keywords..."
          />
          <TextField
            select
            size="small"
            label="Source"
            value={skuSourceFilter}
            onChange={(e) => {
              setSkuSourceFilter(e.target.value);
              setSkuPage(0);
            }}
            sx={{ width: { xs: '100%', sm: 160 } }}
          >
            <MenuItem value="all">All Sources</MenuItem>
            <MenuItem value="matcher">Matcher</MenuItem>
            <MenuItem value="classifier">Classifier</MenuItem>
          </TextField>
          {hasSkuFilters && (
            <Button variant="outlined" size="small" color="inherit" onClick={clearSkuFilters} sx={{ minHeight: 40 }}>
              Clear filters
            </Button>
          )}
        </Stack>
      </Card>

      {isErrorSkus && (
        <Alert
          severity="error"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" onClick={() => refetchSkus()}>
              Retry
            </Button>
          }
        >
          {errorSkus?.message || 'Failed to load processed SKUs.'}
        </Alert>
      )}

      <ProcessedSkusTable
        domain={selectedJob.domain}
        skus={skus}
        totalSkus={totalSkus}
        isLoading={isLoadingSkus}
        hasActiveFilters={hasSkuFilters}
        page={skuPage}
        rowsPerPage={skuRowsPerPage}
        onSelectSku={setSelectedSku}
        onClearFilters={clearSkuFilters}
        onPageChange={(e, newPage) => setSkuPage(newPage)}
        onRowsPerPageChange={(e) => {
          setSkuRowsPerPage(Number.parseInt(e.target.value, 10));
          setSkuPage(0);
        }}
      />

      <SkuDetailDrawer selectedSku={selectedSku} selectedJob={selectedJob} onClose={() => setSelectedSku(null)} />

      <ConfirmDialog
        open={Boolean(rerunJob)}
        onClose={() => setRerunJob(null)}
        title="Job Not Completed Fully"
        message={
          rerunJob
            ? `Job ${rerunJob.id} (${rerunJob.target_sheet || rerunJob.sheet_name || 'N/A'}) had a status of '${
                rerunJob.status
              }' and was not processed fully. Would you like to rerun it?`
            : ''
        }
        onConfirm={async () => {
          if (!rerunJob) return;
          try {
            await rerunIncompleteJob(rerunJob);
            setRerunJob(null);
            navigate('/jobs');
          } catch (err) {
            enqueueSnackbar(err.response?.data?.detail || 'Failed to rerun the job', { variant: 'error' });
            setRerunJob(null);
          }
        }}
        confirmText="Yes, Rerun"
        cancelText="No, Close"
      />
    </PageContainer>
  );
}
