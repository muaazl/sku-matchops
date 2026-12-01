import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Button, Card, MenuItem, Stack, TextField } from '@mui/material';
import { Add } from '@mui/icons-material';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { PageContainer } from '../components/common/PageContainer';
import { PageHeader } from '../components/common/PageHeader';
import { RuleEditorDrawer } from '../components/rules/RuleEditorDrawer';
import { RulesTable } from '../components/rules/RulesTable';
import { useRules } from '../hooks/useRules';
import { ACTION_TYPES, DOMAINS } from '../utils/constants';
import { createEmptyRule, createRowUid, normalizeConditions } from '../utils/ruleUtils';

export default function RulesEngine() {
  const [domain, setDomain] = useState('all');
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(10);
  const [confirm, setConfirm] = useState({ open: false, title: '', message: '', onConfirm: null });
  const initialEditingSnapshotRef = useRef('');

  useEffect(() => {
    setPage(0);
  }, [domain]);

  const {
    filtered,
    localRules,
    isLoading,
    isError,
    error,
    refetch,
    draggedIndex,
    editing,
    setEditing,
    sample,
    sampleError,
    setSample,
    testResult,
    setTestResult,
    isSaving,
    isDeleting,
    isTesting,
    saveEditedRule,
    deleteRuleById,
    runRuleTest,
    autoGenerateSample,
    updateConditions,
    handleDragStart,
    handleDragOver,
    handleDrop,
    handleDragEnd,
    moveRulePriority,
  } = useRules({ domain, page, rowsPerPage });

  const paginatedRows = useMemo(
    () => localRules.slice(page * rowsPerPage, page * rowsPerPage + rowsPerPage),
    [localRules, page, rowsPerPage]
  );

  const openEditorWithSnapshot = (nextRule) => {
    initialEditingSnapshotRef.current = JSON.stringify(nextRule);
    setEditing(nextRule);
    setTestResult(null);
  };

  const handleOpenNewRule = () => {
    openEditorWithSnapshot(createEmptyRule(filtered));
  };

  const handleEditRule = (row) => {
    const ruleCopy = JSON.parse(JSON.stringify(row));
    ruleCopy.conditions = normalizeConditions(ruleCopy.conditions || [], ruleCopy.condition_logic || 'AND', true);
    ruleCopy.actions = (ruleCopy.actions || [])
      .filter((a) => ACTION_TYPES.includes(a.action_type))
      .map((a) => ({ ...a, _uid: a._uid || createRowUid('act') }));
    openEditorWithSnapshot(ruleCopy);
  };

  const handleAttemptCloseEditor = () => {
    if (editing && JSON.stringify(editing) !== initialEditingSnapshotRef.current) {
      setConfirm({
        open: true,
        title: 'Discard Unsaved Changes',
        message: 'You have unsaved rule changes. Discard them and close the editor?',
        confirmText: 'Discard',
        cancelText: 'Keep editing',
        confirmColor: 'warning',
        onConfirm: () => setEditing(null),
      });
      return;
    }
    setEditing(null);
  };

  const handleRequestDelete = (ruleId) => {
    setConfirm({
      open: true,
      title: 'Delete Rule',
      message: `Are you sure you want to delete rule ${ruleId}?`,
      confirmText: 'Yes, delete',
      cancelText: 'Cancel',
      confirmColor: 'error',
      onConfirm: () => deleteRuleById(ruleId),
    });
  };

  return (
    <PageContainer>
      <PageHeader
        title="Rules Engine"
        subtitle="Domain-scoped rules. Edit conditions/actions and test against a sample."
        actions={
          <Button variant="contained" startIcon={<Add sx={{ fontSize: 16 }} />} onClick={handleOpenNewRule}>
            New rule
          </Button>
        }
      />

      <Card sx={{ p: 2, mb: 3 }}>
        <Stack direction="row" spacing={2}>
          <TextField
            select
            size="small"
            label="Domain"
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            sx={{ width: { xs: '100%', sm: 160 } }}
          >
            <MenuItem value="all">All domains</MenuItem>
            {DOMAINS.map((d) => (
              <MenuItem key={d} value={d} sx={{ textTransform: 'capitalize' }}>
                {d}
              </MenuItem>
            ))}
          </TextField>
        </Stack>
      </Card>

      {isError && (
        <Alert
          severity="error"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" onClick={() => refetch()}>
              Retry
            </Button>
          }
        >
          {error?.message || 'Failed to load rules.'}
        </Alert>
      )}

      <RulesTable
        rows={paginatedRows}
        totalCount={filtered.length}
        isLoading={isLoading}
        domain={domain}
        page={page}
        rowsPerPage={rowsPerPage}
        draggedIndex={draggedIndex}
        onDragStart={handleDragStart}
        onDragOver={handleDragOver}
        onDrop={handleDrop}
        onDragEnd={handleDragEnd}
        onMoveUp={(ruleId) => moveRulePriority(ruleId, 'up')}
        onMoveDown={(ruleId) => moveRulePriority(ruleId, 'down')}
        onEditRule={handleEditRule}
        onDeleteRule={handleRequestDelete}
        onNewRule={handleOpenNewRule}
        onPageChange={(event, newPage) => setPage(newPage)}
        onRowsPerPageChange={(event) => {
          setRowsPerPage(Number.parseInt(event.target.value, 10));
          setPage(0);
        }}
      />

      <RuleEditorDrawer
        editing={editing}
        onChangeEditing={setEditing}
        onClose={handleAttemptCloseEditor}
        onUpdateConditions={updateConditions}
        sample={sample}
        sampleError={sampleError}
        onSampleChange={setSample}
        onAutoGenerateSample={autoGenerateSample}
        onRunTest={runRuleTest}
        isTesting={isTesting}
        testResult={testResult}
        isSaving={isSaving}
        isDeleting={isDeleting}
        onSave={saveEditedRule}
        onRequestDelete={handleRequestDelete}
      />

      <ConfirmDialog
        open={confirm.open}
        onClose={() => setConfirm((prev) => ({ ...prev, open: false }))}
        title={confirm.title}
        message={confirm.message}
        onConfirm={() => {
          if (confirm.onConfirm) confirm.onConfirm();
          setConfirm((prev) => ({ ...prev, open: false }));
        }}
        confirmText={confirm.confirmText || 'Yes, delete'}
        cancelText={confirm.cancelText || 'Cancel'}
        confirmColor={confirm.confirmColor || 'error'}
      />
    </PageContainer>
  );
}
