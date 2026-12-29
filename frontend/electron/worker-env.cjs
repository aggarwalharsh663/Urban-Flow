/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

/**
 * The environment of the Python worker (UF-24). The user's environment can hold passwords and keys of other programs,
 * so the worker gets only what Windows and Python need to run, and the settings of Urban Flow itself.
 */

const NEEDED = new Set([
  // Windows: system files, programs, temporary and user folders
  'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC', 'PATH', 'PATHEXT', 'OS', 'TEMP', 'TMP',
  'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'APPDATA', 'LOCALAPPDATA', 'PROGRAMDATA', 'USERNAME', 'USERDOMAIN', 'COMPUTERNAME',
  'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE', 'PROCESSOR_IDENTIFIER',
  // Other systems
  'HOME', 'USER', 'TMPDIR', 'LANG', 'LC_ALL', 'TZ', 'LD_LIBRARY_PATH',
  // How much of the processor and which graphics card the detection uses
  'TORCH_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'CUDA_VISIBLE_DEVICES', 'CUDA_PATH',
  // Settings of Urban Flow without its prefix
  'ALLOW_CUSTOM_UNPINNED_MODELS', 'CUSTOM_TRUSTED_MODEL_SHA256',
]);
const OWN_SETTINGS = /^(URBANFLOW_|URBAN_FLOW_|YOLO_)/;

/** The part of an environment that the worker may see. Windows does not care about upper and lower case in names. */
function workerEnvironment(environment) {
  return Object.fromEntries(Object.entries(environment).filter(([name]) => {
    const upper = name.toUpperCase();
    return NEEDED.has(upper) || OWN_SETTINGS.test(upper);
  }));
}

module.exports = { workerEnvironment };
