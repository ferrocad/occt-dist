#!/usr/bin/env python3
"""Prepare a WASI-portable OCCT source tree.

OCCT 8.0.1 has Emscripten branches but no `__wasi__` ones, so a plain
`wasi-sdk` compile of TKernel stops at the first POSIX call wasi-libc does not
declare (`umask`, `mkdtemp`). This applies the small set of edits that let the
headless modules build under `wasm32-wasip1`, mirroring OCCT's own
`__EMSCRIPTEN__` branches wherever they exist.

Only FoundationClasses (TKernel, Standard, Message) and one TKDESTEP file are
touched; the Visualization/Draw sites are out of scope because those modules are
not built for the browser kernel.

Each edit carries a stable tag and writes it as a `// occt-wasi: <tag>` comment
next to the added branch. An edit is applied iff its tag is absent, so re-running
on an already-prepared tree is a no-op even for edits that repeat their own
anchor inside the replacement. Anchors must still match exactly, so an upstream
change fails loudly rather than producing a half-patched tree.

Usage::

    python3 scripts/prepare-occt-wasi.py SRC
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Edit:
    path: str
    tag: str
    old: str
    new: str


EDITS: list[Edit] = [
    # --- OSD: POSIX calls wasi-libc does not declare -----------------------
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Directory.cxx",
        "dir-umask",
        "  myPath.SystemName(aBuffer);\n"
        "  umask(0);\n"
        "  int aStatus = mkdir(aBuffer.ToCString(), anInternalProt);\n",
        "  myPath.SystemName(aBuffer);\n"
        "#if defined(__wasi__)\n"
        "  // occt-wasi: dir-umask\n"
        "  // wasi-libc declares neither umask() nor mkdtemp(); this path is not\n"
        "  // reachable from the in-memory kernel (the stubs report ENOENT).\n"
        "  (void)anInternalProt;\n"
        "  errno = ENOSYS;\n"
        "  int aStatus = -1;\n"
        "#else\n"
        "  umask(0);\n"
        "  int aStatus = mkdir(aBuffer.ToCString(), anInternalProt);\n"
        "#endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Directory.cxx",
        "dir-tempdir",
        "  // create a temporary directory with 0700 permissions\n"
        '  char aTmpName[] = "/tmp/CSFXXXXXX";\n'
        "  if (nullptr == mkdtemp(aTmpName))\n"
        "  {\n"
        "    return OSD_Directory(); // can't create a directory\n"
        "  }\n"
        "\n"
        "  unlink(aTmpName); // destroys link but directory still exists while current process lives\n"
        "  OSD_Directory aDir;\n"
        "  aDir.SetPath(TCollection_AsciiString(aTmpName));\n"
        "  return aDir;\n",
        "  // create a temporary directory with 0700 permissions\n"
        "#if defined(__wasi__)\n"
        "  // occt-wasi: dir-tempdir\n"
        "  return OSD_Directory(); // no writable filesystem in the kernel\n"
        "#else\n"
        '  char aTmpName[] = "/tmp/CSFXXXXXX";\n'
        "  if (nullptr == mkdtemp(aTmpName))\n"
        "  {\n"
        "    return OSD_Directory(); // can't create a directory\n"
        "  }\n"
        "\n"
        "  unlink(aTmpName); // destroys link but directory still exists while current process lives\n"
        "  OSD_Directory aDir;\n"
        "  aDir.SetPath(TCollection_AsciiString(aTmpName));\n"
        "  return aDir;\n"
        "#endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Path.cxx",
        "path-platform",
        "#elif defined(__EMSCRIPTEN__)\n  return OSD_LinuxREDHAT;\n",
        "#elif defined(__EMSCRIPTEN__) || defined(__wasi__)\n"
        "  // occt-wasi: path-platform\n"
        "  return OSD_LinuxREDHAT;\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Process.cxx",
        "process-pwd",
        "  #if !defined(__EMSCRIPTEN__)\n    #include <pwd.h> // For command getpwuid\n  #endif\n",
        "  #if !defined(__EMSCRIPTEN__) && !defined(__wasi__) // occt-wasi: process-pwd\n"
        "    #include <pwd.h> // For command getpwuid\n"
        "  #endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Process.cxx",
        "process-user",
        "  #if defined(__EMSCRIPTEN__)\n"
        "  // Emscripten SDK raises TODO exception in runtime while calling getpwuid()\n",
        "  #if defined(__EMSCRIPTEN__) || defined(__wasi__) // occt-wasi: process-user\n"
        "  // Emscripten SDK raises TODO exception in runtime while calling getpwuid()\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Process.cxx",
        "process-superuser",
        "  return getuid() == 0;\n",
        "  // occt-wasi: process-superuser\n"
        "  return false; // no users in the kernel\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Process.cxx",
        "process-proc-exe",
        "#elif defined(__linux__)\n"
        "  // get info from /proc/PID/exe\n\n"
        "  TCollection_AsciiString aSimLink =\n"
        '    TCollection_AsciiString("/proc/") + TCollection_AsciiString(getpid()) + "/exe";\n'
        "  char    aBuff[4096];\n"
        "  ssize_t aBytes = readlink(aSimLink.ToCString(), aBuff, 4096);\n"
        "  if (aBytes > 0)\n"
        "  {\n"
        "    aBuff[aBytes] = '\\0';\n"
        "    return TCollection_AsciiString(aBuff);\n"
        "  }\n"
        "  return TCollection_AsciiString();\n",
        "#elif defined(__linux__)\n"
        "#if defined(__wasi__) // occt-wasi: process-proc-exe\n"
        "  return TCollection_AsciiString(); // no /proc in the kernel\n"
        "#else\n"
        "  // get info from /proc/PID/exe\n\n"
        "  TCollection_AsciiString aSimLink =\n"
        '    TCollection_AsciiString("/proc/") + TCollection_AsciiString(getpid()) + "/exe";\n'
        "  char    aBuff[4096];\n"
        "  ssize_t aBytes = readlink(aSimLink.ToCString(), aBuff, 4096);\n"
        "  if (aBytes > 0)\n"
        "  {\n"
        "    aBuff[aBytes] = '\\0';\n"
        "    return TCollection_AsciiString(aBuff);\n"
        "  }\n"
        "  return TCollection_AsciiString();\n"
        "#endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Chronometer.cxx",
        "chronometer-clk",
        "    || defined(__EMSCRIPTEN__)\n  static const long aCLK_TCK = sysconf(_SC_CLK_TCK);\n",
        "    || defined(__EMSCRIPTEN__) || defined(__wasi__) // occt-wasi: chronometer-clk\n"
        "  static const long aCLK_TCK = sysconf(_SC_CLK_TCK);\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_MemInfo.cxx",
        "meminfo-include",
        "#if defined(__EMSCRIPTEN__)\n  #include <emscripten.h>\n",
        "#if defined(__wasi__) // occt-wasi: meminfo-include\n"
        "  // No /proc and no mallinfo() under wasi-libc; counters stay zero.\n"
        "#elif defined(__EMSCRIPTEN__)\n  #include <emscripten.h>\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_MemInfo.cxx",
        "meminfo-counters",
        "  #elif defined(__EMSCRIPTEN__)\n"
        "  if (IsActive(MemHeapUsage) || IsActive(MemWorkingSet) || IsActive(MemWorkingSetPeak))\n"
        "  {\n",
        "  #elif defined(__wasi__) // occt-wasi: meminfo-counters\n"
        "  // Memory counters are not available; leave them at zero.\n"
        "  #elif defined(__EMSCRIPTEN__)\n"
        "  if (IsActive(MemHeapUsage) || IsActive(MemWorkingSet) || IsActive(MemWorkingSetPeak))\n"
        "  {\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_signal.cxx",
        "signal-glibc",
        "  #if !defined(__ANDROID__) && !defined(__QNX__) && !defined(__EMSCRIPTEN__)"
        " && defined(__GLIBC__)\n",
        "  #if !defined(__ANDROID__) && !defined(__QNX__) && !defined(__EMSCRIPTEN__)"
        " && !defined(__wasi__) && defined(__GLIBC__) // occt-wasi: signal-glibc\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_signal.cxx",
        "signal-handlers",
        '  #ifdef SA_SIGINFO\nstatic void Handler(const int theSignal, siginfo_t* /*theSigInfo*/, void* const /*theContext*/)\n  #else\nstatic void Handler(const int theSignal)\n  #endif\n{\n  struct sigaction oldact, act;\n  // re-install the signal\n  if (!sigaction(theSignal, nullptr, &oldact))\n  {\n    // std::cout << " signal is " << theSignal << " handler is " <<  oldact.sa_handler << std::endl;\n    if (sigaction(theSignal, &oldact, &act))\n    {\n      perror("sigaction");\n    }\n  }\n  else\n  {\n    perror("sigaction");\n  }\n\n  // std::cout << "OSD::Handler: signal " << (int) theSignal << " occurred inside a try block " <<\n  // std::endl ;\n  ACT_SIGIO_HANDLER* aSigHandler = ADR_ACT_SIGIO_HANDLER.load(std::memory_order_acquire);\n  if (aSigHandler != nullptr)\n  {\n    (*aSigHandler)();\n  }\n\n  sigset_t set;\n  sigemptyset(&set);\n  switch (theSignal)\n  {\n    case SIGHUP:\n      Standard_ErrorHandler::Abort(OSD_SIGHUP("SIGHUP \'hangup\' detected."));\n      exit(SIGHUP);\n      break;\n    case SIGINT:\n      // For safe handling of Control-C as stop event, arm a variable but do not\n      // generate longjump (we are out of context anyway)\n      fCtrlBrk = true;\n      // Standard_ErrorHandler::Abort(OSD_SIGINT("SIGINT \'interrupt\' detected."));\n      // exit(SIGINT);\n      break;\n    case SIGQUIT:\n      Standard_ErrorHandler::Abort(OSD_SIGQUIT("SIGQUIT \'quit\' detected."));\n      exit(SIGQUIT);\n      break;\n    case SIGILL:\n      Standard_ErrorHandler::Abort(OSD_SIGILL("SIGILL \'illegal instruction\' detected."));\n      exit(SIGILL);\n      break;\n    case SIGKILL:\n      Standard_ErrorHandler::Abort(OSD_SIGKILL("SIGKILL \'kill\' detected."));\n      exit(SIGKILL);\n      break;\n    case SIGBUS:\n      sigaddset(&set, SIGBUS);\n      sigprocmask(SIG_UNBLOCK, &set, nullptr);\n      Standard_ErrorHandler::Abort(OSD_SIGBUS("SIGBUS \'bus error\' detected."));\n      exit(SIGBUS);\n      break;\n    case SIGSEGV:\n      Standard_ErrorHandler::Abort(OSD_SIGSEGV("SIGSEGV \'segmentation violation\' detected."));\n      exit(SIGSEGV);\n      break;\n  #ifdef SIGSYS\n    case SIGSYS:\n      Standard_ErrorHandler::Abort(OSD_SIGSYS("SIGSYS \'bad argument to system call\' detected."));\n      exit(SIGSYS);\n      break;\n  #endif\n    case SIGFPE:\n      sigaddset(&set, SIGFPE);\n      sigprocmask(SIG_UNBLOCK, &set, nullptr);\n  #ifdef __linux__\n      OSD::SetFloatingSignal(true);\n  #endif\n  #if (!defined(__sun)) && (!defined(SOLARIS))\n      Standard_ErrorHandler::Abort(Standard_NumericError("SIGFPE Arithmetic exception detected"));\n      break;\n  #else\n      // Reste SOLARIS\n      if (aSigInfo)\n      {\n        switch (aSigInfo->si_code)\n        {\n          case FPE_FLTDIV_TRAP:\n            Standard_ErrorHandler::Abort(Standard_DivideByZero("Floating Divide By Zero"));\n            break;\n          case FPE_INTDIV_TRAP:\n            Standard_ErrorHandler::Abort(Standard_DivideByZero("Integer Divide By Zero"));\n            break;\n          case FPE_FLTOVF_TRAP:\n            Standard_ErrorHandler::Abort(Standard_Overflow("Floating Overflow"));\n            break;\n          case FPE_INTOVF_TRAP:\n            Standard_ErrorHandler::Abort(Standard_Overflow("Integer Overflow"));\n            break;\n          case FPE_FLTUND_TRAP:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Floating Underflow"));\n            break;\n          case FPE_FLTRES_TRAP:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Floating Point Inexact Result"));\n            break;\n          case FPE_FLTINV_TRAP:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Invalid Floating Point Operation"));\n            break;\n          default:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Numeric Error"));\n            break;\n        }\n      }\n      else\n      {\n        Standard_ErrorHandler::Abort(Standard_NumericError("SIGFPE Arithmetic exception detected"));\n      }\n  #endif\n      break;\n    default:\n  #ifdef OCCT_DEBUG\n      std::cout << "Unexpected signal " << theSignal << std::endl;\n  #endif\n      break;\n  }\n}\n\n  //============================================================================\n  //==== SegvHandler\n  //============================================================================\n  #ifdef SA_SIGINFO\n\nstatic void SegvHandler(const int theSignal, siginfo_t* theSigInfo, void* const theContext)\n{\n  (void)theSignal;\n  (void)theContext;\n  if (theSigInfo != nullptr)\n  {\n    sigset_t set;\n    sigemptyset(&set);\n    sigaddset(&set, SIGSEGV);\n    sigprocmask(SIG_UNBLOCK, &set, nullptr);\n    void* anAddress = theSigInfo->si_addr;\n    {\n      char aMsg[100];\n      Sprintf(aMsg, "SIGSEGV \'segmentation violation\' detected. Address %lx.", (long)anAddress);\n\n      const int aStackLength = OSD_SignalStackTraceLength;\n      const int aStackBufLen = std::max(aStackLength * 200, 2048);\n      char*     aStackBuffer = aStackLength != 0 ? (char*)alloca(aStackBufLen) : nullptr;\n      if (aStackBuffer != nullptr)\n      {\n        memset(aStackBuffer, 0, aStackBufLen);\n        Standard::StackTrace(aStackBuffer, aStackBufLen, aStackLength);\n      }\n\n      Standard_ErrorHandler::Abort(OSD_SIGSEGV(aMsg, aStackBuffer));\n    }\n  }\n    #ifdef OCCT_DEBUG\n  else\n  {\n    std::cout << "Wrong undefined address." << std::endl;\n  }\n    #endif\n  exit(SIGSEGV);\n}\n\n  #elif defined(_hpux) || defined(HPUX)\n// Not ACTIVE ? SA_SIGINFO is defined on SUN, OSF, SGI and HP (and Linux) !\n// pour version 09.07\n\nstatic void SegvHandler(const int theSignal, siginfo_t* theSigInfo, void* const theContext)\n{\n  if (theContext != NULL)\n  {\n    unsigned long aSpace   = ((struct sigcontext*)theContext)->sc_sl.sl_ss.ss_cr20;\n    unsigned long anOffset = ((struct sigcontext*)theContext)->sc_sl.sl_ss.ss_cr21;\n    {\n      char aMsg[100];\n      Sprintf(aMsg, "SIGSEGV \'segmentation violation\' detected. Address %lx", anOffset);\n      Standard_ErrorHandler::Abort(OSD_SIGSEGV(aMsg));\n    }\n  }\n    #ifdef OCCT_DEBUG\n  else\n  {\n    std::cout << "Wrong undefined address." << std::endl;\n  }\n    #endif\n  exit(SIGSEGV);\n}\n\n  #endif\n\n',
        '#if defined(__wasi__) // occt-wasi: signal-handlers\n// wasi-libc declares sigset_t and the SIG* constants but not sigaction() or\n// sigemptyset(), so the handlers are not installed. Keep the SA_SIGINFO\n// declaration shape so OSD::SetSignal still resolves Handler/SegvHandler.\n  #ifdef SA_SIGINFO\nstatic void Handler(const int theSignal, siginfo_t* /*theSigInfo*/, void* const /*theContext*/)\n  #else\nstatic void Handler(const int theSignal)\n  #endif\n{\n  (void)theSignal;\n}\n\n  #ifdef SA_SIGINFO\nstatic void SegvHandler(const int theSignal, siginfo_t* theSigInfo, void* const theContext)\n  #else\nstatic void SegvHandler(const int theSignal)\n  #endif\n{\n  (void)theSignal;\n}\n#else\n  #ifdef SA_SIGINFO\nstatic void Handler(const int theSignal, siginfo_t* /*theSigInfo*/, void* const /*theContext*/)\n  #else\nstatic void Handler(const int theSignal)\n  #endif\n{\n  struct sigaction oldact, act;\n  // re-install the signal\n  if (!sigaction(theSignal, nullptr, &oldact))\n  {\n    // std::cout << " signal is " << theSignal << " handler is " <<  oldact.sa_handler << std::endl;\n    if (sigaction(theSignal, &oldact, &act))\n    {\n      perror("sigaction");\n    }\n  }\n  else\n  {\n    perror("sigaction");\n  }\n\n  // std::cout << "OSD::Handler: signal " << (int) theSignal << " occurred inside a try block " <<\n  // std::endl ;\n  ACT_SIGIO_HANDLER* aSigHandler = ADR_ACT_SIGIO_HANDLER.load(std::memory_order_acquire);\n  if (aSigHandler != nullptr)\n  {\n    (*aSigHandler)();\n  }\n\n  sigset_t set;\n  sigemptyset(&set);\n  switch (theSignal)\n  {\n    case SIGHUP:\n      Standard_ErrorHandler::Abort(OSD_SIGHUP("SIGHUP \'hangup\' detected."));\n      exit(SIGHUP);\n      break;\n    case SIGINT:\n      // For safe handling of Control-C as stop event, arm a variable but do not\n      // generate longjump (we are out of context anyway)\n      fCtrlBrk = true;\n      // Standard_ErrorHandler::Abort(OSD_SIGINT("SIGINT \'interrupt\' detected."));\n      // exit(SIGINT);\n      break;\n    case SIGQUIT:\n      Standard_ErrorHandler::Abort(OSD_SIGQUIT("SIGQUIT \'quit\' detected."));\n      exit(SIGQUIT);\n      break;\n    case SIGILL:\n      Standard_ErrorHandler::Abort(OSD_SIGILL("SIGILL \'illegal instruction\' detected."));\n      exit(SIGILL);\n      break;\n    case SIGKILL:\n      Standard_ErrorHandler::Abort(OSD_SIGKILL("SIGKILL \'kill\' detected."));\n      exit(SIGKILL);\n      break;\n    case SIGBUS:\n      sigaddset(&set, SIGBUS);\n      sigprocmask(SIG_UNBLOCK, &set, nullptr);\n      Standard_ErrorHandler::Abort(OSD_SIGBUS("SIGBUS \'bus error\' detected."));\n      exit(SIGBUS);\n      break;\n    case SIGSEGV:\n      Standard_ErrorHandler::Abort(OSD_SIGSEGV("SIGSEGV \'segmentation violation\' detected."));\n      exit(SIGSEGV);\n      break;\n  #ifdef SIGSYS\n    case SIGSYS:\n      Standard_ErrorHandler::Abort(OSD_SIGSYS("SIGSYS \'bad argument to system call\' detected."));\n      exit(SIGSYS);\n      break;\n  #endif\n    case SIGFPE:\n      sigaddset(&set, SIGFPE);\n      sigprocmask(SIG_UNBLOCK, &set, nullptr);\n  #ifdef __linux__\n      OSD::SetFloatingSignal(true);\n  #endif\n  #if (!defined(__sun)) && (!defined(SOLARIS))\n      Standard_ErrorHandler::Abort(Standard_NumericError("SIGFPE Arithmetic exception detected"));\n      break;\n  #else\n      // Reste SOLARIS\n      if (aSigInfo)\n      {\n        switch (aSigInfo->si_code)\n        {\n          case FPE_FLTDIV_TRAP:\n            Standard_ErrorHandler::Abort(Standard_DivideByZero("Floating Divide By Zero"));\n            break;\n          case FPE_INTDIV_TRAP:\n            Standard_ErrorHandler::Abort(Standard_DivideByZero("Integer Divide By Zero"));\n            break;\n          case FPE_FLTOVF_TRAP:\n            Standard_ErrorHandler::Abort(Standard_Overflow("Floating Overflow"));\n            break;\n          case FPE_INTOVF_TRAP:\n            Standard_ErrorHandler::Abort(Standard_Overflow("Integer Overflow"));\n            break;\n          case FPE_FLTUND_TRAP:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Floating Underflow"));\n            break;\n          case FPE_FLTRES_TRAP:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Floating Point Inexact Result"));\n            break;\n          case FPE_FLTINV_TRAP:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Invalid Floating Point Operation"));\n            break;\n          default:\n            Standard_ErrorHandler::Abort(Standard_NumericError("Numeric Error"));\n            break;\n        }\n      }\n      else\n      {\n        Standard_ErrorHandler::Abort(Standard_NumericError("SIGFPE Arithmetic exception detected"));\n      }\n  #endif\n      break;\n    default:\n  #ifdef OCCT_DEBUG\n      std::cout << "Unexpected signal " << theSignal << std::endl;\n  #endif\n      break;\n  }\n}\n\n  //============================================================================\n  //==== SegvHandler\n  //============================================================================\n  #ifdef SA_SIGINFO\n\nstatic void SegvHandler(const int theSignal, siginfo_t* theSigInfo, void* const theContext)\n{\n  (void)theSignal;\n  (void)theContext;\n  if (theSigInfo != nullptr)\n  {\n    sigset_t set;\n    sigemptyset(&set);\n    sigaddset(&set, SIGSEGV);\n    sigprocmask(SIG_UNBLOCK, &set, nullptr);\n    void* anAddress = theSigInfo->si_addr;\n    {\n      char aMsg[100];\n      Sprintf(aMsg, "SIGSEGV \'segmentation violation\' detected. Address %lx.", (long)anAddress);\n\n      const int aStackLength = OSD_SignalStackTraceLength;\n      const int aStackBufLen = std::max(aStackLength * 200, 2048);\n      char*     aStackBuffer = aStackLength != 0 ? (char*)alloca(aStackBufLen) : nullptr;\n      if (aStackBuffer != nullptr)\n      {\n        memset(aStackBuffer, 0, aStackBufLen);\n        Standard::StackTrace(aStackBuffer, aStackBufLen, aStackLength);\n      }\n\n      Standard_ErrorHandler::Abort(OSD_SIGSEGV(aMsg, aStackBuffer));\n    }\n  }\n    #ifdef OCCT_DEBUG\n  else\n  {\n    std::cout << "Wrong undefined address." << std::endl;\n  }\n    #endif\n  exit(SIGSEGV);\n}\n\n  #elif defined(_hpux) || defined(HPUX)\n// Not ACTIVE ? SA_SIGINFO is defined on SUN, OSF, SGI and HP (and Linux) !\n// pour version 09.07\n\nstatic void SegvHandler(const int theSignal, siginfo_t* theSigInfo, void* const theContext)\n{\n  if (theContext != NULL)\n  {\n    unsigned long aSpace   = ((struct sigcontext*)theContext)->sc_sl.sl_ss.ss_cr20;\n    unsigned long anOffset = ((struct sigcontext*)theContext)->sc_sl.sl_ss.ss_cr21;\n    {\n      char aMsg[100];\n      Sprintf(aMsg, "SIGSEGV \'segmentation violation\' detected. Address %lx", anOffset);\n      Standard_ErrorHandler::Abort(OSD_SIGSEGV(aMsg));\n    }\n  }\n    #ifdef OCCT_DEBUG\n  else\n  {\n    std::cout << "Wrong undefined address." << std::endl;\n  }\n    #endif\n  exit(SIGSEGV);\n}\n\n  #endif\n\n#endif // occt-wasi: signal-handlers\n',
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_signal.cxx",
        "signal-setsignal",
        "void OSD::SetSignal(OSD_SignalMode theSignalMode, bool theFloatingSignal)\n{\n"
        "  SetFloatingSignal(theFloatingSignal);\n",
        "void OSD::SetSignal(OSD_SignalMode theSignalMode, bool theFloatingSignal)\n{\n"
        "  SetFloatingSignal(theFloatingSignal);\n"
        "#if defined(__wasi__) // occt-wasi: signal-setsignal\n"
        "  // wasi-libc has no sigaction(); there is no handler to install.\n"
        "  (void)theSignalMode;\n"
        "  OSD_WasSetSignal = theSignalMode;\n"
        "  return;\n"
        "#else\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_signal.cxx",
        "signal-setsignal-end",
        "                              << '\\n');\n"
        "  }\n"
        "}\n",
        "                              << '\\n');\n"
        "  }\n"
        "#endif // occt-wasi: signal-setsignal-end\n"
        "}\n",
    ),
    # --- Remaining TKernel POSIX uses (found by a whole-kit sweep) --------
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_File.cxx",
        "file-tempfile",
        '  char aTmpName[] = "/tmp/CSFXXXXXX";\n'
        "  myFileChannel   = mkstemp(aTmpName);\n"
        "  const TCollection_AsciiString aName(aTmpName);\n"
        "  const OSD_Path                aPath(aName);\n"
        "  SetPath(aPath);\n"
        '  myFILE = fdopen(myFileChannel, "w+");\n',
        "#if defined(__wasi__) // occt-wasi: file-tempfile\n"
        "  // wasi-libc has no mkstemp(); report the failure like an open error.\n"
        "  myFileChannel = -1;\n"
        "  myFILE        = nullptr;\n"
        "#else\n"
        '  char aTmpName[] = "/tmp/CSFXXXXXX";\n'
        "  myFileChannel   = mkstemp(aTmpName);\n"
        "  const TCollection_AsciiString aName(aTmpName);\n"
        "  const OSD_Path                aPath(aName);\n"
        "  SetPath(aPath);\n"
        '  myFILE = fdopen(myFileChannel, "w+");\n'
        "#endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Host.cxx",
        "host-netdb",
        "  #include <netdb.h>       // This is for 'gethostbyname'\n",
        "  #if !defined(__wasi__) // occt-wasi: host-netdb\n"
        "  #include <netdb.h>       // This is for 'gethostbyname'\n"
        "  #endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Host.cxx",
        "host-name",
        "{\n  TCollection_AsciiString result;\n  char                    value[65];\n",
        "{\n"
        "#if defined(__wasi__) // occt-wasi: host-name\n"
        "  return TCollection_AsciiString(); // no host identity in the kernel\n"
        "#else\n"
        "  TCollection_AsciiString result;\n  char                    value[65];\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Host.cxx",
        "host-name-close",
        "  result = value;\n  return (result);\n}\n",
        "  result = value;\n  return (result);\n#endif // occt-wasi: host-name-close\n}\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
        "syslog-include",
        "  #include <syslog.h>\n",
        "  #if !defined(__wasi__) // occt-wasi: syslog-include\n"
        "  #include <syslog.h>\n"
        "  #endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
        "syslog-priority",
        "static int getSysLogPriority(const Message_Gravity theGravity)\n{\n",
        "#if defined(__wasi__) // occt-wasi: syslog-priority\n"
        "static int getSysLogPriority(const Message_Gravity) { return 0; }\n"
        "#else\n"
        "static int getSysLogPriority(const Message_Gravity theGravity)\n{\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
        "syslog-priority-close",
        "  return LOG_DEBUG;\n}\n#endif\n\nIMPLEMENT_STANDARD_RTTIEXT",
        "  return LOG_DEBUG;\n}\n#endif // occt-wasi: syslog-priority-close\n#endif\n\n"
        "IMPLEMENT_STANDARD_RTTIEXT",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Standard/Standard_StackTrace.cxx",
        "stacktrace-include",
        "#elif !defined(_WIN32) && !(defined(TARGET_OS_IPHONE) && TARGET_OS_IPHONE)\n"
        "  #include <execinfo.h>\n",
        "#elif defined(__wasi__) // occt-wasi: stacktrace-include\n"
        "  // No execinfo.h under wasi-libc.\n"
        "#elif !defined(_WIN32) && !(defined(TARGET_OS_IPHONE) && TARGET_OS_IPHONE)\n"
        "  #include <execinfo.h>\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Standard/Standard_StackTrace.cxx",
        "stacktrace-wasi",
        "#elif defined(__ANDROID__)\n"
        '  Message::SendTrace("Standard::StackTrace() is not implemented for this platform");\n',
        "#elif defined(__wasi__) // occt-wasi: stacktrace-wasi\n"
        '  Message::SendTrace("Standard::StackTrace() is not implemented for this platform");\n'
        "  return false;\n"
        "#elif defined(__ANDROID__)\n"
        '  Message::SendTrace("Standard::StackTrace() is not implemented for this platform");\n',
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_File.cxx",
        "file-setlock",
        "void OSD_File::SetLock(const OSD_LockType theLock)\n"
        "{\n"
        "  if (!IsOpen())\n"
        "  {\n"
        '    throw Standard_ProgramError("OSD_File::SetLock(): file is not open");\n'
        "  }\n"
        "#ifdef _WIN32\n",
        "void OSD_File::SetLock(const OSD_LockType theLock)\n"
        "{\n"
        "  if (!IsOpen())\n"
        "  {\n"
        '    throw Standard_ProgramError("OSD_File::SetLock(): file is not open");\n'
        "  }\n"
        "#if defined(__wasi__) // occt-wasi: file-setlock\n"
        "  // wasi-libc has no advisory locking; record the mode only.\n"
        "  myLock = theLock;\n"
        "#else\n"
        "#ifdef _WIN32\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_File.cxx",
        "file-setlock-close",
        "  else\n"
        "  {\n"
        "    myLock = theLock;\n"
        "  }\n"
        "#endif\n"
        "}\n"
        "\n"
        "#if defined(__CYGWIN32__) || defined(__MINGW32__)\n",
        "  else\n"
        "  {\n"
        "    myLock = theLock;\n"
        "  }\n"
        "#endif\n"
        "#endif // occt-wasi: file-setlock-close\n"
        "}\n"
        "\n"
        "#if defined(__CYGWIN32__) || defined(__MINGW32__)\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_File.cxx",
        "file-unlock",
        "void OSD_File::UnLock()\n{\n"
        "  if (!IsOpen())\n"
        "  {\n"
        '    throw Standard_ProgramError("OSD_File::UnLock(): file is not open");\n'
        "  }\n"
        "#ifdef _WIN32\n",
        "void OSD_File::UnLock()\n{\n"
        "  if (!IsOpen())\n"
        "  {\n"
        '    throw Standard_ProgramError("OSD_File::UnLock(): file is not open");\n'
        "  }\n"
        "#if defined(__wasi__) // occt-wasi: file-unlock\n"
        "  myLock = OSD_NoLock;\n"
        "#else\n"
        "#ifdef _WIN32\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_File.cxx",
        "file-unlock-close",
        "  else\n"
        "  {\n"
        "    myLock = OSD_NoLock;\n"
        "  }\n"
        "#endif\n"
        "}\n"
        "\n"
        "//=================================================================================================\n"
        "\n"
        "size_t OSD_File::Size()\n",
        "  else\n"
        "  {\n"
        "    myLock = OSD_NoLock;\n"
        "  }\n"
        "#endif\n"
        "#endif // occt-wasi: file-unlock-close\n"
        "}\n"
        "\n"
        "//=================================================================================================\n"
        "\n"
        "size_t OSD_File::Size()\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Host.cxx",
        "host-internet-address",
        "TCollection_AsciiString OSD_Host::InternetAddress()\n{\n",
        "TCollection_AsciiString OSD_Host::InternetAddress()\n{\n"
        "#if defined(__wasi__) // occt-wasi: host-internet-address\n"
        "  return TCollection_AsciiString(\"127.0.0.1\"); // no sockets in the kernel\n"
        "#else\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/OSD/OSD_Host.cxx",
        "host-internet-address-close",
        "  Sprintf(buffer, \"%d.%d.%d.%d\", a, b, c, d);\n"
        "  result = buffer;\n"
        "  return (result);\n"
        "}\n",
        "  Sprintf(buffer, \"%d.%d.%d.%d\", a, b, c, d);\n"
        "  result = buffer;\n"
        "  return (result);\n"
        "#endif // occt-wasi: host-internet-address-close\n"
        "}\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
        "syslog-ctor",
        "#elif defined(__ANDROID__)\n  //\n#elif defined(__EMSCRIPTEN__)\n  //\n#else\n"
        "  openlog(myEventSourceName.ToCString(), LOG_PID | LOG_NDELAY, LOG_USER);\n#endif\n",
        "#elif defined(__ANDROID__)\n  //\n"
        "#elif defined(__EMSCRIPTEN__) || defined(__wasi__) // occt-wasi: syslog-ctor\n  //\n#else\n"
        "  openlog(myEventSourceName.ToCString(), LOG_PID | LOG_NDELAY, LOG_USER);\n#endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
        "syslog-dtor",
        "#elif defined(__ANDROID__)\n  //\n#elif defined(__EMSCRIPTEN__)\n  //\n#else\n"
        "  closelog();\n#endif\n",
        "#elif defined(__ANDROID__)\n  //\n"
        "#elif defined(__EMSCRIPTEN__) || defined(__wasi__) // occt-wasi: syslog-dtor\n  //\n#else\n"
        "  closelog();\n#endif\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
        "syslog-send",
        "#elif defined(__EMSCRIPTEN__)\n"
        "  // don't use bogus emscripten_log() corrupting UNICODE strings\n",
        "#elif defined(__wasi__) // occt-wasi: syslog-send\n"
        "  (void)theString; // no syslog in the kernel\n"
        "#elif defined(__EMSCRIPTEN__)\n"
        "  // don't use bogus emscripten_log() corrupting UNICODE strings\n",
    ),
    # --- Message ----------------------------------------------------------
    Edit(
        "src/FoundationClasses/TKernel/Message/Message_PrinterOStream.cxx",
        "printer-ostream",
        "#elif defined(__EMSCRIPTEN__)\n  // Terminal capabilities are undefined on this platform.\n",
        "#elif defined(__EMSCRIPTEN__) || defined(__wasi__) // occt-wasi: printer-ostream\n"
        "  // Terminal capabilities are undefined on this platform.\n",
    ),
    # --- Standard ---------------------------------------------------------
    Edit(
        "src/FoundationClasses/TKernel/Standard/Standard_Assert.hxx",
        "assert-debugbreak",
        "  #elif defined(__EMSCRIPTEN__)\n    #include <emscripten.h>\n"
        "    #define Standard_ASSERT_DBGBREAK_() emscripten_debugger()\n  #else\n",
        "  #elif defined(__wasi__) // occt-wasi: assert-debugbreak\n"
        "    // wasm has no trap instruction we can name; treat as a no-op.\n"
        "    #define Standard_ASSERT_DBGBREAK_() ((void)0)\n"
        "  #elif defined(__EMSCRIPTEN__)\n    #include <emscripten.h>\n"
        "    #define Standard_ASSERT_DBGBREAK_() emscripten_debugger()\n  #else\n",
    ),
    Edit(
        "src/FoundationClasses/TKernel/Standard/Standard_Atomic.hxx",
        "atomic-intrinsics",
        "#if defined(__GCC_HAVE_SYNC_COMPARE_AND_SWAP_4) || defined(__EMSCRIPTEN__)\n",
        "#if defined(__GCC_HAVE_SYNC_COMPARE_AND_SWAP_4) || defined(__EMSCRIPTEN__)"
        " || defined(__wasi__) // occt-wasi: atomic-intrinsics\n",
    ),
    # --- DataExchange -----------------------------------------------------
    Edit(
        "src/DataExchange/TKDESTEP/STEPConstruct/STEPConstruct_AP203Context.cxx",
        "step-pwd",
        "#if !defined(_WIN32) && !defined(__ANDROID__) && !defined(__EMSCRIPTEN__)\n"
        "  #include <pwd.h>\n#endif\n",
        "#if !defined(_WIN32) && !defined(__ANDROID__) && !defined(__EMSCRIPTEN__)"
        " && !defined(__wasi__) // occt-wasi: step-pwd\n"
        "  #include <pwd.h>\n#endif\n",
    ),
    Edit(
        "src/DataExchange/TKDESTEP/STEPConstruct/STEPConstruct_AP203Context.cxx",
        "step-user",
        "#if !defined(_WIN32) && !defined(__ANDROID__) && !defined(__EMSCRIPTEN__)\n"
        "    if (!user.IsEmpty())\n",
        "#if !defined(_WIN32) && !defined(__ANDROID__) && !defined(__EMSCRIPTEN__)"
        " && !defined(__wasi__) // occt-wasi: step-user\n"
        "    if (!user.IsEmpty())\n",
    ),
    Edit(
        "src/DataExchange/TKDESTEP/STEPConstruct/STEPConstruct_AP203Context.cxx",
        "step-timezone",
        "    int shift = int(timezone);\n",
        "#if defined(__wasi__) // occt-wasi: step-timezone\n"
        "    int shift = 0; // no TZ database in the kernel\n"
        "#else\n"
        "    int shift = int(timezone);\n"
        "#endif\n",
    ),
    Edit(
        "adm/cmake/occt_defs_flags.cmake",
        "convert-signals-wasi",
        "  add_definitions(-DOCC_CONVERT_SIGNALS)\n",
        "  # occt-wasi: convert-signals-wasi\n"
        "  # OCC_CONVERT_SIGNALS turns OCC_CATCH_SIGNALS into setjmp()/longjmp()\n"
        "  # calls. WASI has no POSIX signals, OSD's handlers are stubbed, and\n"
        "  # LLVM 22's SJLJ lowering miscompiles at least one of those callers\n"
        "  # (an invalid br_table), so the signal path is compile-time disabled\n"
        "  # for wasm and C++ exceptions are the only mechanism.\n"
        "  if (NOT CMAKE_SYSTEM_NAME STREQUAL \"WASI\")\n"
        "    add_definitions(-DOCC_CONVERT_SIGNALS)\n"
        "  endif()\n",
    ),
]

# Considered and left unchanged: their Emscripten branches are already valid
# under __wasi__ (no POSIX-only call is reached).
REVIEWED_NO_CHANGE = (
    "src/FoundationClasses/TKernel/Message/Message_PrinterSystemLog.cxx",
    "src/FoundationClasses/TKernel/Standard/Standard_StackTrace.cxx",
)


def apply(src: Path) -> tuple[int, int]:
    """Apply every edit; return (applied, already_applied)."""
    applied = 0
    already = 0
    for edit in EDITS:
        path = src / edit.path
        if not path.is_file():
            raise FileNotFoundError(edit.path)
        text = path.read_text()
        tag = f"occt-wasi: {edit.tag}"
        if tag in text:
            already += 1
            continue
        count = text.count(edit.old)
        if count != 1:
            raise ValueError(f"{edit.path}: {edit.tag} matched {count} time(s), expected 1")
        path.write_text(text.replace(edit.old, edit.new, 1))
        applied += 1
    return applied, already


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: prepare-occt-wasi.py SRC", file=sys.stderr)
        return 2
    src = Path(argv[1])
    if not (src / "src" / "FoundationClasses").is_dir():
        print(f"prepare-occt-wasi: {src} does not look like an OCCT source tree", file=sys.stderr)
        return 2
    try:
        applied, already = apply(src)
    except FileNotFoundError as error:
        print(f"prepare-occt-wasi: missing {error}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"prepare-occt-wasi: {error}", file=sys.stderr)
        return 1
    print(
        f"prepare-occt-wasi: applied {applied} edit(s), {already} already patched "
        f"({len(REVIEWED_NO_CHANGE)} reviewed without change)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
