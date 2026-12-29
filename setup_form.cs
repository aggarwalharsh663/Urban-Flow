/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Urban Flow Setup")]
[assembly: AssemblyDescription("Urban Flow Adaptive Traffic Signal System Complete Standalone Installer")]
[assembly: AssemblyConfiguration("Release")]
[assembly: AssemblyCompany("Urban Flow")]
[assembly: AssemblyProduct("Urban Flow Desktop Application")]
[assembly: AssemblyCopyright("Copyright © 2026 Urban Flow")]
[assembly: AssemblyTrademark("Urban Flow")]
[assembly: AssemblyCulture("")]
[assembly: ComVisible(false)]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace UrbanFlowSetup
{
    [ComImport]
    [Guid("00021401-0000-0000-C000-000000000046")]
    internal class ShellLink { }

    [ComImport]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    [Guid("000214F9-0000-0000-C000-000000000046")]
    internal interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cchMaxPath, out IntPtr pfd, uint fFlags);
        void GetIDList(out IntPtr ppidl);
        void SetIDList(IntPtr pidl);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cchMaxName);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cchMaxPath);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cchMaxPath);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
        void GetHotkey(out short pwHotkey);
        void SetHotkey(short wHotkey);
        void GetShowCmd(out int piShowCmd);
        void SetShowCmd(int iShowCmd);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cchIconPath, out int piIcon);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
        void Resolve(IntPtr hwnd, uint fFlags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
    }

    [ComImport]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    [Guid("0000010b-0000-0000-C000-000000000046")]
    internal interface IPersistFile
    {
        void GetClassID(out Guid pClassID);
        void IsDirty();
        void Load([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, uint dwMode);
        void Save([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, [MarshalAs(UnmanagedType.Bool)] bool fRemember);
        void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string pszFileName);
        void GetCurFile([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder ppszFileName);
    }

    public class SetupForm : Form
    {
        private ProgressBar progressBar;
        private Label lblStatus;
        private Label lblTitle;
        private Label lblDesc;
        private Button btnInstall;
        private CheckBox chkDesktopShortcut;
        private CheckBox chkLaunchNow;
        private TextBox txtInstallPath;

        /// <summary>build_setup_exe.py puts the checksum here. Without it nothing is installed (UF-16).</summary>
        public static string ExpectedPayloadSha256 = "";

        public static bool FixedTimeHexEquals(string a, string b)
        {
            if (a == null || b == null || a.Length != b.Length)
                return false;
            int diff = 0;
            for (int i = 0; i < a.Length; i++)
            {
                diff |= char.ToUpperInvariant(a[i]) ^ char.ToUpperInvariant(b[i]);
            }
            return diff == 0;
        }

        public SetupForm(string initialPath = null)
        {
            InitializeComponent();

            if (!string.IsNullOrWhiteSpace(initialPath))
            {
                txtInstallPath.Text = initialPath.Trim('"', ' ');
            }
        }

        private void InitializeComponent()
        {
            this.Text = "Urban Flow Setup - Complete Standalone Installer";
            this.Size = new Size(580, 430);
            this.StartPosition = FormStartPosition.CenterScreen;
            this.FormBorderStyle = FormBorderStyle.FixedDialog;
            this.MaximizeBox = false;
            this.MinimizeBox = true;
            this.BackColor = Color.FromArgb(12, 14, 18);
            this.ForeColor = Color.FromArgb(240, 242, 245);

            try
            {
                this.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
            catch { }

            PictureBox picLogo = new PictureBox();
            picLogo.Location = new Point(30, 22);
            picLogo.Size = new Size(54, 54);
            picLogo.SizeMode = PictureBoxSizeMode.Zoom;
            try
            {
                using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("urban_flow_emblem.png"))
                {
                    if (stream != null) picLogo.Image = Image.FromStream(stream);
                }
            }
            catch { }
            if (picLogo.Image == null && this.Icon != null)
            {
                picLogo.Image = this.Icon.ToBitmap();
            }
            this.Controls.Add(picLogo);

            lblTitle = new Label();
            lblTitle.Text = "Urban Flow Setup";
            lblTitle.Font = new Font("Segoe UI", 18, FontStyle.Bold);
            lblTitle.ForeColor = Color.FromArgb(245, 190, 40);
            lblTitle.Location = new Point(96, 20);
            lblTitle.Size = new Size(430, 32);
            this.Controls.Add(lblTitle);

            lblDesc = new Label();
            lblDesc.Text = "Install Urban Flow Adaptive Traffic Signal System with local AI models, video tracking & Python runtime on this PC.";
            lblDesc.Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            lblDesc.ForeColor = Color.FromArgb(160, 170, 185);
            lblDesc.Location = new Point(98, 54);
            lblDesc.Size = new Size(430, 38);
            this.Controls.Add(lblDesc);

            Label lblPathTag = new Label();
            lblPathTag.Text = "Installation Directory:";
            lblPathTag.Font = new Font("Segoe UI", 9, FontStyle.Bold);
            lblPathTag.ForeColor = Color.FromArgb(226, 232, 240);
            lblPathTag.Location = new Point(32, 120);
            lblPathTag.Size = new Size(200, 22);
            this.Controls.Add(lblPathTag);

            string defaultDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs",
                "Urban Flow"
            );

            txtInstallPath = new TextBox();
            txtInstallPath.Text = defaultDir;
            txtInstallPath.Font = new Font("Segoe UI", 9.5f);
            txtInstallPath.Location = new Point(32, 145);
            txtInstallPath.Size = new Size(400, 28);
            txtInstallPath.BackColor = Color.FromArgb(23, 27, 38);
            txtInstallPath.ForeColor = Color.White;
            txtInstallPath.BorderStyle = BorderStyle.FixedSingle;
            this.Controls.Add(txtInstallPath);

            Button btnBrowse = new Button();
            btnBrowse.Text = "Browse...";
            btnBrowse.Font = new Font("Segoe UI", 9);
            btnBrowse.Location = new Point(440, 144);
            btnBrowse.Size = new Size(95, 29);
            btnBrowse.FlatStyle = FlatStyle.Flat;
            btnBrowse.BackColor = Color.FromArgb(30, 41, 59);
            btnBrowse.ForeColor = Color.FromArgb(226, 232, 240);
            btnBrowse.Click += (s, e) =>
            {
                using (FolderBrowserDialog fbd = new FolderBrowserDialog())
                {
                    fbd.SelectedPath = txtInstallPath.Text;
                    if (fbd.ShowDialog() == DialogResult.OK)
                    {
                        txtInstallPath.Text = Path.Combine(fbd.SelectedPath, "Urban Flow");
                    }
                }
            };
            this.Controls.Add(btnBrowse);

            chkDesktopShortcut = new CheckBox();
            chkDesktopShortcut.Text = "Create Desktop shortcut";
            chkDesktopShortcut.Font = new Font("Segoe UI", 9.5f);
            chkDesktopShortcut.ForeColor = Color.FromArgb(226, 232, 240);
            chkDesktopShortcut.Checked = true;
            chkDesktopShortcut.Location = new Point(32, 190);
            chkDesktopShortcut.Size = new Size(300, 25);
            this.Controls.Add(chkDesktopShortcut);

            chkLaunchNow = new CheckBox();
            chkLaunchNow.Text = "Launch Urban Flow after installation completes";
            chkLaunchNow.Font = new Font("Segoe UI", 9.5f);
            chkLaunchNow.ForeColor = Color.FromArgb(226, 232, 240);
            chkLaunchNow.Checked = true;
            chkLaunchNow.Location = new Point(32, 220);
            chkLaunchNow.Size = new Size(400, 25);
            this.Controls.Add(chkLaunchNow);

            progressBar = new ProgressBar();
            progressBar.Location = new Point(32, 265);
            progressBar.Size = new Size(502, 18);
            progressBar.Style = ProgressBarStyle.Continuous;
            progressBar.Visible = false;
            this.Controls.Add(progressBar);

            lblStatus = new Label();
            lblStatus.Text = "Ready to install.";
            lblStatus.Font = new Font("Segoe UI", 9);
            lblStatus.ForeColor = Color.FromArgb(160, 170, 185);
            lblStatus.Location = new Point(32, 290);
            lblStatus.Size = new Size(500, 22);
            this.Controls.Add(lblStatus);

            btnInstall = new Button();
            btnInstall.Text = "Install Urban Flow";
            btnInstall.Font = new Font("Segoe UI", 10.5f, FontStyle.Bold);
            btnInstall.Location = new Point(364, 325);
            btnInstall.Size = new Size(170, 40);
            btnInstall.FlatStyle = FlatStyle.Flat;
            btnInstall.BackColor = Color.FromArgb(245, 190, 40);
            btnInstall.ForeColor = Color.FromArgb(12, 14, 18);
            btnInstall.Cursor = Cursors.Hand;
            btnInstall.Click += BtnInstall_Click;
            this.Controls.Add(btnInstall);
        }

        public static bool IsSafeZipEntry(string entryFullName, string targetDir, out string canonicalDestPath)
        {
            canonicalDestPath = null;
            if (string.IsNullOrWhiteSpace(entryFullName) || string.IsNullOrWhiteSpace(targetDir))
                return false;

            // Reject null bytes and invalid path characters
            if (entryFullName.IndexOf('\0') >= 0 || entryFullName.IndexOfAny(Path.GetInvalidPathChars()) >= 0)
                return false;

            // Reject explicit directory traversal components (e.g. ".." as a path segment)
            string[] segments = entryFullName.Split(new char[] { '/', '\\' }, StringSplitOptions.None);
            foreach (string seg in segments)
            {
                if (seg.Trim() == "..")
                    return false;
            }

            // Reject rooted, drive-letter, UNC, and device paths
            if (entryFullName.StartsWith("/") || entryFullName.StartsWith("\\") || entryFullName.Contains(":"))
                return false;
            if (Path.IsPathRooted(entryFullName))
                return false;

            // Normalize slashes to current platform directory separator
            string normalizedEntry = entryFullName.Replace(Path.AltDirectorySeparatorChar, Path.DirectorySeparatorChar);

            // Canonicalize target root and ensure trailing separator
            string canonicalRoot;
            try
            {
                canonicalRoot = Path.GetFullPath(targetDir);
            }
            catch
            {
                return false;
            }
            if (!canonicalRoot.EndsWith(Path.DirectorySeparatorChar.ToString()))
                canonicalRoot += Path.DirectorySeparatorChar;

            // Combine and canonicalize destination path
            string fullDest;
            try
            {
                string combinedPath = Path.Combine(canonicalRoot, normalizedEntry);
                fullDest = Path.GetFullPath(combinedPath);
            }
            catch
            {
                return false;
            }

            // Determine if entry is root directory itself or descendant
            string rootWithoutTrailingSep = canonicalRoot.TrimEnd(Path.DirectorySeparatorChar);
            bool isRoot = string.Equals(fullDest, rootWithoutTrailingSep, StringComparison.OrdinalIgnoreCase);
            bool isDescendant = fullDest.StartsWith(canonicalRoot, StringComparison.OrdinalIgnoreCase);

            bool isDirectoryEntry = entryFullName.EndsWith("/") || entryFullName.EndsWith("\\");
            if (!isDescendant && !(isRoot && isDirectoryEntry))
                return false;

            canonicalDestPath = fullDest;
            return true;
        }

        public static bool HasReparsePointInPath(string fullPath, string rootDir)
        {
            try
            {
                if (string.IsNullOrWhiteSpace(fullPath) || string.IsNullOrWhiteSpace(rootDir))
                    return true;

                string canonicalRoot = Path.GetFullPath(rootDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                string canonicalTarget = Path.GetFullPath(fullPath);

                if (File.Exists(canonicalTarget))
                {
                    FileInfo fi = new FileInfo(canonicalTarget);
                    if ((fi.Attributes & FileAttributes.ReparsePoint) != 0)
                    {
                        return true;
                    }
                }

                string checkPath = canonicalTarget;
                while (!string.IsNullOrEmpty(checkPath) && !File.Exists(checkPath) && !Directory.Exists(checkPath))
                {
                    checkPath = Path.GetDirectoryName(checkPath);
                }

                if (string.IsNullOrEmpty(checkPath))
                {
                    checkPath = canonicalRoot;
                }

                DirectoryInfo current = File.Exists(checkPath)
                    ? new DirectoryInfo(Path.GetDirectoryName(checkPath))
                    : new DirectoryInfo(checkPath);

                while (current != null)
                {
                    if ((current.Attributes & FileAttributes.ReparsePoint) != 0)
                    {
                        return true;
                    }
                    if (string.Equals(current.FullName.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar), canonicalRoot, StringComparison.OrdinalIgnoreCase))
                    {
                        break;
                    }
                    current = current.Parent;
                }

                return false;
            }
            catch
            {
                return true;
            }
        }

        /// <summary>
        /// The full path of a folder in which Urban Flow may be installed: a new or empty one, or one with Urban Flow
        /// in it. A folder with other files could lose them, so it is refused (UF-16). Nothing is changed here.
        /// </summary>
        public static string CheckTarget(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) throw new IOException("Please choose an installation folder.");
            path = path.Trim().Trim('"', ' ', '\t');
            if (path.EndsWith(":")) path += "\\"; // "C:" is the drive, not the current folder on it
            string target = Path.GetFullPath(path);
            if (target.StartsWith("\\\\")) throw new IOException("Please choose a folder on this computer, not on the network.");
            string root = Path.GetPathRoot(target);
            target = target.TrimEnd('\\');
            if (target.Length <= root.TrimEnd('\\').Length) throw new IOException("Please choose a folder, not a whole drive.");
            if (File.Exists(target)) throw new IOException("There is a file with the name of this folder.");
            if (HasReparsePointInPath(target, target)) throw new IOException("This folder is a link to another one. Please choose the real folder.");
            if (Directory.Exists(target) && Directory.GetFileSystemEntries(target).Length > 0
                && !File.Exists(Path.Combine(target, "install.log"))
                && !File.Exists(Path.Combine(target, "frontend", "electron", "main.cjs")))
            {
                throw new IOException("This folder contains other files. Please choose a new or empty folder.");
            }
            return target;
        }

        /// <summary>True if groups to which every user of this computer belongs can change the files.</summary>
        private static bool OthersCanWrite(string folder)
        {
            WellKnownSidType[] everybody = {
                WellKnownSidType.WorldSid, WellKnownSidType.AuthenticatedUserSid, WellKnownSidType.BuiltinUsersSid,
                WellKnownSidType.InteractiveSid, WellKnownSidType.LocalSid, WellKnownSidType.NetworkSid,
                WellKnownSidType.BuiltinGuestsSid, WellKnownSidType.AnonymousSid, WellKnownSidType.AccountDomainUsersSid
            };
            const int writing = (int)(FileSystemRights.WriteData | FileSystemRights.AppendData | FileSystemRights.Delete
                | FileSystemRights.DeleteSubdirectoriesAndFiles | FileSystemRights.ChangePermissions | FileSystemRights.TakeOwnership)
                | 0x40000000 | 0x10000000; // GENERIC_WRITE, GENERIC_ALL
            foreach (FileSystemAccessRule rule in Directory.GetAccessControl(folder, AccessControlSections.Access)
                .GetAccessRules(true, true, typeof(SecurityIdentifier)))
            {
                SecurityIdentifier who = (SecurityIdentifier)rule.IdentityReference;
                if (rule.AccessControlType == AccessControlType.Allow && ((int)rule.FileSystemRights & writing) != 0
                    && Array.Exists(everybody, who.IsWellKnown))
                {
                    return true;
                }
            }
            return false;
        }

        /// <summary>
        /// A folder directly on a drive, such as C:\Urban Flow, lets every user of the computer change the programs that
        /// the others start. Then only this user, administrators and Windows keep the right to write (UF-16). A folder
        /// that is already private, such as the suggested one, is left as it is.
        /// </summary>
        private static void KeepOthersFromWriting(string folder)
        {
            if (!OthersCanWrite(folder)) return;
            const InheritanceFlags all = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit;
            DirectorySecurity rules = new DirectorySecurity();
            rules.SetAccessRuleProtection(true, false);
            foreach (IdentityReference who in new IdentityReference[] {
                WindowsIdentity.GetCurrent().User, new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null) })
            {
                rules.AddAccessRule(new FileSystemAccessRule(who, FileSystemRights.FullControl, all, PropagationFlags.None, AccessControlType.Allow));
            }
            rules.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinUsersSid, null),
                FileSystemRights.ReadAndExecute, all, PropagationFlags.None, AccessControlType.Allow));
            Directory.SetAccessControl(folder, rules);
            if (OthersCanWrite(folder)) // for example a USB stick, which has no permissions
                throw new IOException("Every user could change the program in this folder. Please choose a folder on an NTFS drive.");
        }

        private static bool PayloadIsGenuine(Stream payload)
        {
            using (SHA256 sha = SHA256.Create())
            {
                string actual = BitConverter.ToString(sha.ComputeHash(payload)).Replace("-", "");
                payload.Position = 0;
                return FixedTimeHexEquals(actual, ExpectedPayloadSha256);
            }
        }

        /// <summary>
        /// A complete new file takes the place of the old one, and gets the permissions of the folder. If the old file is
        /// in use for more than a moment, it stays and the installation fails: old and new code must not be mixed.
        /// </summary>
        private static void InstallFile(ZipArchiveEntry entry, string path)
        {
            string fresh = path + ".new-" + Guid.NewGuid().ToString("N");
            try
            {
                entry.ExtractToFile(fresh, false);
                for (int attempt = 1; ; attempt++)
                {
                    try
                    {
                        if (File.Exists(path))
                        {
                            File.SetAttributes(path, FileAttributes.Normal);
                            File.Delete(path);
                        }
                        File.Move(fresh, path);
                        return;
                    }
                    catch (Exception ex)
                    {
                        if (!(ex is IOException || ex is UnauthorizedAccessException)) throw;
                        if (attempt == 4) throw new IOException("This file could not be replaced: " + entry.FullName + ". Please close Urban Flow and try again.", ex);
                        Thread.Sleep(150 * attempt);
                    }
                }
            }
            finally
            {
                try { File.Delete(fresh); } catch { }
            }
        }

        /// <summary>The running programs of this installation. Other programs with the same names are not ours (UF-16).</summary>
        public static List<Process> ProcessesOf(string targetDir)
        {
            string folder = Path.GetFullPath(targetDir).TrimEnd('\\') + "\\";
            List<Process> found = new List<Process>();
            foreach (string name in new string[] { "Urban Flow", "electron", "python", "pythonw", "node" })
            {
                foreach (Process p in Process.GetProcessesByName(name))
                {
                    try
                    {
                        if (p.MainModule.FileName.StartsWith(folder, StringComparison.OrdinalIgnoreCase)) found.Add(p);
                    }
                    catch { } // a program of another user, or it has just ended
                }
            }
            return found;
        }

        private static void CloseExistingProcesses(string targetDir)
        {
            foreach (Process p in ProcessesOf(targetDir))
            {
                try
                {
                    p.CloseMainWindow();
                    p.WaitForExit(600);
                    if (!p.HasExited)
                    {
                        p.Kill();
                        p.WaitForExit(1000);
                    }
                }
                catch { }
            }
        }

        private void BtnInstall_Click(object sender, EventArgs e)
        {
            string targetDir;
            try
            {
                targetDir = CheckTarget(txtInstallPath.Text);
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Invalid Path", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            btnInstall.Enabled = false;
            txtInstallPath.Enabled = false;
            chkDesktopShortcut.Enabled = false;
            chkLaunchNow.Enabled = false;
            progressBar.Visible = true;
            progressBar.Value = 0;

            bool createShortcut = chkDesktopShortcut.Checked;
            bool launch = chkLaunchNow.Checked;

            Thread worker = new Thread(() =>
            {
                bool success = PerformInstallationCore(targetDir, createShortcut, launch, (pct, status) =>
                {
                    try
                    {
                        if (this.InvokeRequired)
                        {
                            this.Invoke((MethodInvoker)delegate
                            {
                                if (pct >= 0)
                                {
                                    progressBar.Value = Math.Min(100, Math.Max(0, pct));
                                    lblStatus.Text = status;
                                    if (pct == 100)
                                    {
                                        lblStatus.ForeColor = Color.FromArgb(46, 213, 115);
                                    }
                                }
                                else
                                {
                                    progressBar.Visible = false;
                                    lblStatus.Text = status;
                                    lblStatus.ForeColor = Color.FromArgb(239, 68, 68);
                                    btnInstall.Enabled = true;
                                    txtInstallPath.Enabled = true;
                                }
                            });
                        }
                    }
                    catch { }
                });

                try
                {
                    if (this.InvokeRequired)
                    {
                        this.Invoke((MethodInvoker)delegate
                        {
                            if (success)
                            {
                                MessageBox.Show(
                                    "Urban Flow has been successfully installed!\n\nAll components, local AI models, and video analysis engines are ready to run.\n\nLocation: " + targetDir,
                                    "Urban Flow Installed",
                                    MessageBoxButtons.OK,
                                    MessageBoxIcon.Information
                                );
                                this.Close();
                            }
                            else
                            {
                                MessageBox.Show(
                                    lblStatus.Text + "\n\n'install.log' in the installation folder can contain details.",
                                    "Error",
                                    MessageBoxButtons.OK,
                                    MessageBoxIcon.Error
                                );
                            }
                        });
                    }
                }
                catch { }
            });

            worker.IsBackground = true;
            worker.Start();
        }

        public static bool PerformInstallationCore(string targetDir, bool createShortcut, bool launch, Action<int, string> progress, bool silent = false)
        {
            string logFile = null; // no log in a folder that was refused
            try
            {
                targetDir = CheckTarget(targetDir);
                if (progress != null) progress(0, "Checking the installer...");

                Assembly asm = Assembly.GetExecutingAssembly();
                using (Stream zipStream = asm.GetManifestResourceStream("urban_flow_payload.zip"))
                {
                    if (zipStream == null)
                    {
                        throw new FileNotFoundException("Embedded installation payload 'urban_flow_payload.zip' not found in executable.");
                    }

                    if (!PayloadIsGenuine(zipStream))
                    {
                        throw new InvalidDataException("This installer is damaged or was changed. Please download it again.");
                    }

                    using (ZipArchive archive = new ZipArchive(zipStream, ZipArchiveMode.Read))
                    {
                        // Validate all entries before extraction
                        foreach (ZipArchiveEntry entry in archive.Entries)
                        {
                            string checkDest;
                            if (!IsSafeZipEntry(entry.FullName, targetDir, out checkDest))
                            {
                                throw new Exception(string.Format("Installation payload contains invalid entry: {0}", entry.FullName));
                            }
                            if (HasReparsePointInPath(checkDest, targetDir))
                            {
                                throw new Exception(string.Format("Installation target lies beneath a directory junction or reparse point: {0}", entry.FullName));
                            }
                        }

                        string log = Path.Combine(targetDir, "install.log");
                        if (HasReparsePointInPath(log, targetDir)) throw new IOException("install.log is a link to another file.");

                        // Everything is checked. From here on the computer is changed.
                        if (progress != null) progress(0, "Closing existing Urban Flow instances...");
                        CloseExistingProcesses(targetDir);
                        Thread.Sleep(300);

                        if (progress != null) progress(2, "Preparing installation directory...");
                        bool isNew = !Directory.Exists(targetDir);
                        Directory.CreateDirectory(targetDir);
                        KeepOthersFromWriting(targetDir);
                        if (isNew && Directory.GetFileSystemEntries(targetDir).Length > 0)
                            throw new IOException("Another program is writing into the installation folder.");
                        logFile = log;
                        try
                        {
                            File.WriteAllText(logFile, string.Format("[{0}] Starting Urban Flow extraction to: {1}\r\n", DateTime.UtcNow.ToString("o"), targetDir));
                        }
                        catch { }

                        int total = archive.Entries.Count;
                        int count = 0;

                        foreach (ZipArchiveEntry entry in archive.Entries)
                        {
                            count++;
                            string fullDestPath;
                            if (!IsSafeZipEntry(entry.FullName, targetDir, out fullDestPath) || HasReparsePointInPath(fullDestPath, targetDir))
                            {
                                throw new IOException("The installation folder was changed during the installation: " + entry.FullName);
                            }

                            if (string.IsNullOrEmpty(entry.Name))
                            {
                                if (!Directory.Exists(fullDestPath))
                                    Directory.CreateDirectory(fullDestPath);
                            }
                            else
                            {
                                string dir = Path.GetDirectoryName(fullDestPath);
                                if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                                    Directory.CreateDirectory(dir);

                                InstallFile(entry, fullDestPath);
                            }

                            if (count % 100 == 0 || count == total)
                            {
                                int pct = (int)((count * 95.0) / total);
                                if (progress != null)
                                    progress(pct, string.Format("Extracting components ({0}%)... {1}", pct, entry.Name));
                            }
                        }
                    }
                }

                if (progress != null) progress(96, "Finishing installation...");

                // Conceal internal legal and ownership verification files from default Explorer view
                try
                {
                    string[] hideFiles = new string[] { "NOTICE", "LICENSE", "CONTRIBUTING.md", "HarshAggarwal.cer", "scripts", ".urban_flow" };
                    foreach (string hf in hideFiles)
                    {
                        string fullPath = Path.Combine(targetDir, hf);
                        if (File.Exists(fullPath))
                        {
                            File.SetAttributes(fullPath, File.GetAttributes(fullPath) | FileAttributes.Hidden);
                        }
                        else if (Directory.Exists(fullPath))
                        {
                            DirectoryInfo di = new DirectoryInfo(fullPath);
                            di.Attributes |= FileAttributes.Hidden;
                        }
                    }
                }
                catch { }

                if (createShortcut)
                {
                    if (progress != null) progress(98, "Creating Desktop shortcut...");
                    CreateShortcuts(targetDir);
                }

                try
                {
                    File.AppendAllText(logFile, string.Format("[{0}] Installation completed successfully.\r\n", DateTime.UtcNow.ToString("o")));
                }
                catch { }

                if (progress != null) progress(100, "Installation completed successfully!");

                if (launch)
                {
                    LaunchApp(targetDir, silent);
                }

                return true;
            }
            catch (Exception ex)
            {
                try
                {
                    if (logFile != null) File.AppendAllText(logFile, string.Format("[{0}] ERROR: {1}\r\n{2}\r\n", DateTime.UtcNow.ToString("o"), ex.Message, ex.StackTrace));
                }
                catch { }
                if (progress != null) progress(-1, "Installation error: " + ex.Message);
                return false;
            }
        }

        public static bool LocateElectron(string baseDir, out string electronExe, out string frontendDir)
        {
            electronExe = null;
            frontendDir = null;

            if (!string.IsNullOrWhiteSpace(baseDir))
            {
                string localFrontend = Path.Combine(baseDir, "frontend");
                string localElectron = Path.Combine(localFrontend, "node_modules", "electron", "dist", "electron.exe");
                if (File.Exists(localElectron) && Directory.Exists(localFrontend))
                {
                    electronExe = Path.GetFullPath(localElectron);
                    frontendDir = Path.GetFullPath(localFrontend);
                    return true;
                }

                string directElectron = Path.Combine(baseDir, "node_modules", "electron", "dist", "electron.exe");
                if (File.Exists(directElectron) && Directory.Exists(baseDir))
                {
                    electronExe = Path.GetFullPath(directElectron);
                    frontendDir = Path.GetFullPath(baseDir);
                    return true;
                }

                // If base directory was specified, restrict lookup to this installation
                return false;
            }

            string progFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
            if (!string.IsNullOrEmpty(progFiles))
            {
                string pfFrontend = Path.Combine(progFiles, "Urban Flow", "frontend");
                string pfElectron = Path.Combine(pfFrontend, "node_modules", "electron", "dist", "electron.exe");
                if (File.Exists(pfElectron))
                {
                    electronExe = Path.GetFullPath(pfElectron);
                    frontendDir = Path.GetFullPath(pfFrontend);
                    return true;
                }
            }

            string progFilesX86 = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86);
            if (!string.IsNullOrEmpty(progFilesX86))
            {
                string pfx86Frontend = Path.Combine(progFilesX86, "Urban Flow", "frontend");
                string pfx86Electron = Path.Combine(pfx86Frontend, "node_modules", "electron", "dist", "electron.exe");
                if (File.Exists(pfx86Electron))
                {
                    electronExe = Path.GetFullPath(pfx86Electron);
                    frontendDir = Path.GetFullPath(pfx86Frontend);
                    return true;
                }
            }

            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!string.IsNullOrEmpty(localAppData))
            {
                string appDataFrontend = Path.Combine(localAppData, "Programs", "Urban Flow", "frontend");
                string appDataElectron = Path.Combine(appDataFrontend, "node_modules", "electron", "dist", "electron.exe");
                if (File.Exists(appDataElectron))
                {
                    electronExe = Path.GetFullPath(appDataElectron);
                    frontendDir = Path.GetFullPath(appDataFrontend);
                    return true;
                }
            }

            return false;
        }

        public static bool LaunchElectron(string baseDir, string extraArgs = null)
        {
            string electronExe, frontendDir;
            if (!LocateElectron(baseDir, out electronExe, out frontendDir))
            {
                return false;
            }

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = electronExe;
            string arguments = "\"" + frontendDir + "\"";
            if (!string.IsNullOrWhiteSpace(extraArgs))
            {
                arguments += " " + extraArgs.Trim();
            }
            psi.Arguments = arguments;
            psi.WorkingDirectory = frontendDir;
            psi.WindowStyle = ProcessWindowStyle.Normal;
            psi.CreateNoWindow = false;
            psi.UseShellExecute = true;

            Process.Start(psi);
            return true;
        }

        private static void CreateShortcuts(string targetDir)
        {
            string iconPath = Path.Combine(targetDir, "frontend", "public", "favicon.ico");
            try
            {
                string desktopPath = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                string shortcutPath = Path.Combine(desktopPath, "Urban Flow.lnk");

                string electronExe, frontendDir;
                if (!LocateElectron(targetDir, out electronExe, out frontendDir))
                {
                    frontendDir = Path.Combine(targetDir, "frontend");
                    electronExe = Path.Combine(frontendDir, "node_modules", "electron", "dist", "electron.exe");
                }

                string vbsPath = Path.Combine(targetDir, "Urban Flow.vbs");
                string wscriptExe = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "wscript.exe");

                IShellLinkW link = (IShellLinkW)new ShellLink();
                link.SetDescription("Urban Flow - Adaptive Traffic Signal System");
                if (File.Exists(vbsPath) && File.Exists(wscriptExe))
                {
                    link.SetPath(wscriptExe);
                    link.SetArguments("\"" + vbsPath + "\"");
                    link.SetWorkingDirectory(targetDir);
                }
                else if (File.Exists(electronExe))
                {
                    link.SetPath(electronExe);
                    link.SetArguments("\"" + frontendDir + "\"");
                    link.SetWorkingDirectory(frontendDir);
                }
                if (File.Exists(iconPath))
                {
                    link.SetIconLocation(iconPath, 0);
                }

                IPersistFile file = (IPersistFile)link;
                file.Save(shortcutPath, false);

                string startMenuPath = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                if (Directory.Exists(startMenuPath))
                {
                    string startMenuShortcut = Path.Combine(startMenuPath, "Urban Flow.lnk");
                    file.Save(startMenuShortcut, false);
                }
            }
            catch
            {
                try
                {
                    // Fallback to PowerShell WScript.Shell shortcut creation if COM interop fails
                    string desktopPath = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                    string shortcutPath = Path.Combine(desktopPath, "Urban Flow.lnk");
                    string vbsPath = Path.Combine(targetDir, "Urban Flow.vbs");
                    string wscriptExe = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "wscript.exe");
                    string target = File.Exists(vbsPath) && File.Exists(wscriptExe) ? wscriptExe : Path.Combine(targetDir, "Run Urban Flow.bat");
                    string args = File.Exists(vbsPath) && File.Exists(wscriptExe) ? ("\"" + vbsPath + "\"") : "";
                    string psScript = string.Format(
                        "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('{0}'); $s.TargetPath = '{1}'; $s.Arguments = '{2}'; $s.WorkingDirectory = '{3}'; if (Test-Path '{4}') {{ $s.IconLocation = '{4}' }}; $s.Save()",
                        shortcutPath.Replace("'", "''"),
                        target.Replace("'", "''"),
                        args.Replace("'", "''"),
                        targetDir.Replace("'", "''"),
                        iconPath.Replace("'", "''")
                    );
                    string encodedCommand = Convert.ToBase64String(Encoding.Unicode.GetBytes(psScript));
                    ProcessStartInfo psi = new ProcessStartInfo(
                        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "WindowsPowerShell", "v1.0", "powershell.exe"), // not one next to the installer
                        "-NoProfile -NonInteractive -EncodedCommand " + encodedCommand);
                    psi.CreateNoWindow = true;
                    psi.UseShellExecute = false;
                    Process p = Process.Start(psi);
                    if (p != null) p.WaitForExit(3000);
                }
                catch { }
            }
        }

        private static void LaunchApp(string targetDir, bool silent = false)
        {
            try
            {
                string vbs = Path.Combine(targetDir, "Urban Flow.vbs");
                if (File.Exists(vbs))
                {
                    string wscript = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "wscript.exe");
                    ProcessStartInfo psi = new ProcessStartInfo(wscript, "\"" + vbs + "\"");
                    psi.WorkingDirectory = targetDir;
                    psi.UseShellExecute = true;
                    Process.Start(psi);
                    return;
                }

                if (!LaunchElectron(targetDir))
                {
                    string msg = "Urban Flow installation completed, but the application runtime was not found.";
                    if (!silent)
                    {
                        MessageBox.Show(
                            msg,
                            "Urban Flow - Missing Application Runtime",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Warning
                        );
                    }
                    else
                    {
                        Console.Error.WriteLine(msg);
                    }
                }
            }
            catch (Exception ex)
            {
                if (!silent)
                {
                    MessageBox.Show("Unable to launch Urban Flow:\n\n" + ex.Message, "Launch Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                else
                {
                    Console.Error.WriteLine("Unable to launch Urban Flow: " + ex.Message);
                }
            }
        }

        [STAThread]
        static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string targetPath = null;
            bool silent = false;
            bool disableLaunch = false;

            if (args != null)
            {
                foreach (string arg in args)
                {
                    if (string.Equals(arg, "/S", StringComparison.OrdinalIgnoreCase) ||
                        string.Equals(arg, "--silent", StringComparison.OrdinalIgnoreCase) ||
                        string.Equals(arg, "-s", StringComparison.OrdinalIgnoreCase))
                    {
                        silent = true;
                    }
                    else if (string.Equals(arg, "--no-launch", StringComparison.OrdinalIgnoreCase))
                    {
                        disableLaunch = true;
                    }
                    else if (!arg.StartsWith("-") && !arg.StartsWith("/"))
                    {
                        targetPath = arg;
                    }
                }
            }

            if (silent)
            {
                if (string.IsNullOrWhiteSpace(targetPath))
                {
                    targetPath = Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                        "Programs",
                        "Urban Flow"
                    );
                }

                bool ok = PerformInstallationCore(targetPath, true, !disableLaunch, (pct, status) =>
                {
                    try { Console.WriteLine(string.Format("[{0}%] {1}", pct, status)); } catch { }
                }, true);

                Environment.Exit(ok ? 0 : 1);
                return;
            }

            Application.Run(new SetupForm(targetPath));
        }
    }
}
