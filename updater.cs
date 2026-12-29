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
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Urban Flow Update")]
[assembly: AssemblyDescription("Urban Flow Adaptive Traffic Signal System Updater")]
[assembly: AssemblyConfiguration("Release")]
[assembly: AssemblyCompany("Urban Flow")]
[assembly: AssemblyProduct("Urban Flow Desktop Application")]
[assembly: AssemblyCopyright("Copyright © 2026 Urban Flow")]
[assembly: AssemblyTrademark("Urban Flow")]
[assembly: AssemblyCulture("")]
[assembly: ComVisible(false)]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace UrbanFlowUpdater
{
    /// <summary>Why an update was refused. The text is shown to the user, so it contains no internals.</summary>
    public class UpdateRejectedException : Exception
    {
        public UpdateRejectedException(string message) : base(message) { }
    }

    /// <summary>
    /// Checks and installs a signed update package (UF-08). The package is a ZIP file with exactly three parts:
    ///   update-manifest.txt   version, and size and SHA-256 of the payload and of each file in it
    ///   update-manifest.sig   RSA signature (SHA-256) of the manifest
    ///   update-payload.zip    the files
    /// The public key is part of this program. Nothing in a package is used before the signature is checked, and the
    /// installed version is not touched before every file is checked. update_packaging.py makes the packages.
    /// </summary>
    public static class UpdatePackage
    {
        public const string ManifestName = "update-manifest.txt";
        public const string SignatureName = "update-manifest.sig";
        public const string PayloadName = "update-payload.zip";
        private const string Header = "urban-flow-update 1";
        private const string WorkName = ".urban-flow-update";
        private const string VersionFile = "frontend/package.json";
        private const int MinimumKeyBits = 3072;
        private const long MaximumPayload = 4L * 1024 * 1024 * 1024;

        // Users keep their settings, tokens and recordings, and the bundled Python only changes with the full installer
        private static readonly string[] ProtectedFolders = { "backend/data/", "backend/uploads/", "backend/reports/",
            "backend/logs/", "backend/python/", "frontend/node_modules/", "simulator/data/clips/" };
        private static readonly string[] Folders = { "backend/", "frontend/", "simulator/", "vit_sim/" };
        private static readonly string[] Programs = { "Urban Flow.exe", "updater.exe" };
        private static readonly HashSet<string> FileTypes = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
            ".py", ".pt", ".torchscript", ".json", ".html", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".css", ".png", ".ico",
            ".svg", ".jpg", ".jpeg", ".webp", ".woff", ".woff2", ".webmanifest", ".txt", ".md", ".csv", ".xml", ".sumocfg", ".sh",
            ".bin", ".bat", ".ps1", ".vbs", ".cs", ".manifest", ".lock", ".toml" };
        private static readonly Regex VersionPattern = new Regex(@"\A(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\z", RegexOptions.CultureInvariant);

        private class Item
        {
            public string Path;
            public string Sha256;
            public long Size;
        }

        private class Manifest
        {
            public Version Version;
            public Item Payload;
            public List<Item> Files = new List<Item>();
        }

        /// <summary>Installs the package and returns its version. After an exception the installed version is unchanged.</summary>
        public static string Apply(Stream package, string targetDir, string publicKeyXml, Action<int, string> progress = null, Action beforeInstall = null)
        {
            string target = Path.GetFullPath(targetDir).TrimEnd(Path.DirectorySeparatorChar);
            string work = Path.Combine(target, WorkName);
            if (!File.Exists(Path.Combine(target, VersionFile)))
                throw new UpdateRejectedException("Urban Flow is not installed here. Please use the installer.");
            if (Program.HasReparsePointInPath(work, target))
                throw new UpdateRejectedException("The installation folder contains a link, so the update was not installed.");

            using (OpenLock(target))
            {
                Recover(target);  // an update before this one may have been cut off
                if (package == null)
                    throw new UpdateRejectedException("No update package was found.");
                try
                {
                    Directory.CreateDirectory(work);
                    Manifest manifest = Unpack(package, work, publicKeyXml, InstalledVersion(target), progress);
                    if (beforeInstall != null) beforeInstall();
                    Install(target, work, manifest, progress);
                    return manifest.Version.ToString();
                }
                catch (InvalidDataException)
                {
                    throw new UpdateRejectedException("The update package is damaged. Nothing was changed.");
                }
                finally
                {
                    // With a journal the folder is still needed to repair the installation
                    if (!File.Exists(Path.Combine(work, "journal.txt"))) DeleteFolder(work);
                }
            }
        }

        private static FileStream OpenLock(string target)
        {
            try
            {
                return new FileStream(Path.Combine(target, WorkName + ".lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None, 4096, FileOptions.DeleteOnClose);
            }
            catch (IOException)
            {
                throw new UpdateRejectedException("Another update is already running.");
            }
        }

        // ---- checking ----------------------------------------------------------------------------------------------

        private static Manifest Unpack(Stream package, string work, string publicKeyXml, Version installed, Action<int, string> progress)
        {
            using (ZipArchive outer = new ZipArchive(package, ZipArchiveMode.Read, true))
            {
                string[] names = outer.Entries.Select(e => e.FullName).OrderBy(n => n, StringComparer.Ordinal).ToArray();
                if (!names.Contains(SignatureName))
                    throw new UpdateRejectedException("The update is not signed, so it was refused.");
                if (!names.SequenceEqual(new string[] { SignatureName, ManifestName, PayloadName }))
                    throw new UpdateRejectedException("This is not an Urban Flow update package.");

                byte[] text = ReadSmall(outer.GetEntry(ManifestName), 8 * 1024 * 1024);
                VerifySignature(text, ReadSmall(outer.GetEntry(SignatureName), 1024), publicKeyXml);
                Manifest manifest = Parse(text);
                if (manifest.Version.CompareTo(installed) <= 0)
                    throw new UpdateRejectedException(string.Format("Version {0} is already installed. This update has version {1}.", installed, manifest.Version));

                // CreateNew and no sharing: nobody else can prepare or change the file between the check and its use
                using (FileStream payload = new FileStream(Path.Combine(work, "payload.zip"), FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
                {
                    using (Stream source = outer.GetEntry(PayloadName).Open())
                        CopyChecked(source, payload, manifest.Payload);
                    payload.Position = 0;
                    using (ZipArchive zip = new ZipArchive(payload, ZipArchiveMode.Read, true))
                    {
                        CheckEntries(zip, manifest);
                        string staged = Path.Combine(work, "new");
                        Directory.CreateDirectory(staged);
                        Program.ExtractArchiveSafely(zip, staged, progress, true);
                        foreach (Item file in manifest.Files)
                            using (FileStream stream = File.OpenRead(Full(staged, file.Path)))
                                CopyChecked(stream, Stream.Null, file);
                    }
                }
                if (VersionOf(Full(Path.Combine(work, "new"), VersionFile)).CompareTo(manifest.Version) != 0)
                    throw new UpdateRejectedException("The version of the update is not valid.");
                return manifest;
            }
        }

        private static byte[] ReadSmall(ZipArchiveEntry entry, int limit)
        {
            using (Stream stream = entry.Open())
            using (MemoryStream result = new MemoryStream())
            {
                byte[] buffer = new byte[8192];
                int count;
                while ((count = stream.Read(buffer, 0, buffer.Length)) > 0)
                {
                    if (result.Length + count > limit) throw new InvalidDataException();
                    result.Write(buffer, 0, count);
                }
                return result.ToArray();
            }
        }

        private static void VerifySignature(byte[] data, byte[] signature, string publicKeyXml)
        {
            if (string.IsNullOrWhiteSpace(publicKeyXml))
                throw new UpdateRejectedException("This copy of Urban Flow has no key to check updates. Please use the installer.");
            bool valid;
            try
            {
                using (RSACryptoServiceProvider rsa = new RSACryptoServiceProvider())
                {
                    rsa.PersistKeyInCsp = false;
                    rsa.FromXmlString(publicKeyXml);
                    valid = rsa.KeySize >= MinimumKeyBits && rsa.VerifyData(data, "SHA256", signature);
                }
            }
            catch (CryptographicException)
            {
                valid = false;
            }
            if (!valid)
                throw new UpdateRejectedException("The signature of the update is not valid, so it was refused.");
        }

        private static Manifest Parse(byte[] data)
        {
            UpdateRejectedException invalid = new UpdateRejectedException("The description of the update is not valid.");
            string text;
            try { text = new UTF8Encoding(false, true).GetString(data); }
            catch (ArgumentException) { throw invalid; }
            string[] lines = text.Split('\n');
            if (lines.Length < 5 || lines[0] != Header || lines[lines.Length - 1] != "" || !lines[1].StartsWith("version ", StringComparison.Ordinal))
                throw invalid;
            if (!VersionPattern.IsMatch(lines[1].Substring(8)))
                throw new UpdateRejectedException("The version of the update is not valid.");

            Manifest manifest = new Manifest { Version = new Version(lines[1].Substring(8)) };
            HashSet<string> seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 2; i < lines.Length - 1; i++)
            {
                Match m = Regex.Match(lines[i], @"\A(payload|file) ([0-9a-f]{64}) (\d{1,12})(?: (.+))?\z", RegexOptions.CultureInvariant);
                long size;
                if (!m.Success || !long.TryParse(m.Groups[3].Value, NumberStyles.None, CultureInfo.InvariantCulture, out size)) throw invalid;
                Item item = new Item { Sha256 = m.Groups[2].Value, Size = size, Path = m.Groups[4].Value };
                if ((i == 2) != (m.Groups[1].Value == "payload") || (i == 2) != (item.Path == "")) throw invalid;
                if (i == 2)
                {
                    if (size > MaximumPayload) throw invalid;
                    manifest.Payload = item;
                    continue;
                }
                if (!IsAllowedPath(item.Path) || !seen.Add(item.Path))
                    throw new UpdateRejectedException("The update contains a file that does not belong in an update.");
                manifest.Files.Add(item);
            }
            if (!seen.Contains(VersionFile)) throw invalid;
            return manifest;
        }

        /// <summary>Only program files of Urban Flow. No hidden files, user data, settings or other programs.</summary>
        public static bool IsAllowedPath(string path)
        {
            if (string.IsNullOrEmpty(path) || path.Length > 200) return false;
            foreach (string part in path.Split('/'))
            {
                if (part == "" || part[0] == '.' || part[0] == ' ' || part.EndsWith(".") || part.EndsWith(" ")) return false;
                if (part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) return false;  // also : and \
                if (Regex.IsMatch(part, @"~\d", RegexOptions.CultureInvariant)) return false;  // short names of Windows, a second name for a protected folder
                if (Regex.IsMatch(part, @"\A(con|prn|aux|nul|com\d|lpt\d)(\..*)?\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)) return false;
            }
            if (Programs.Contains(path, StringComparer.OrdinalIgnoreCase)) return true;
            if (path.Contains("/") && !Folders.Any(f => path.StartsWith(f, StringComparison.OrdinalIgnoreCase))) return false;
            if (ProtectedFolders.Any(f => path.StartsWith(f, StringComparison.OrdinalIgnoreCase))) return false;
            return FileTypes.Contains(Path.GetExtension(path));
        }

        private static void CheckEntries(ZipArchive zip, Manifest manifest)
        {
            Dictionary<string, Item> expected = manifest.Files.ToDictionary(f => f.Path, StringComparer.Ordinal);
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                Item file;
                int unixType = (entry.ExternalAttributes >> 16) & 0xF000;
                bool ordinaryFile = (unixType == 0 || unixType == 0x8000) && (entry.ExternalAttributes & 0x450) == 0;  // no folder, link or device
                if (!ordinaryFile || !expected.TryGetValue(entry.FullName, out file) || entry.Length != file.Size)
                    throw new UpdateRejectedException("The update contains an unexpected entry.");
                expected.Remove(entry.FullName);  // so a second entry with the same name is unexpected
            }
            if (expected.Count > 0)
                throw new UpdateRejectedException("The update is not complete.");
        }

        private static void CopyChecked(Stream source, Stream destination, Item expected)
        {
            using (SHA256 sha = SHA256.Create())
            {
                byte[] buffer = new byte[1024 * 1024];
                long total = 0;
                int count;
                while ((count = source.Read(buffer, 0, buffer.Length)) > 0)
                {
                    total += count;
                    if (total > expected.Size) break;
                    sha.TransformBlock(buffer, 0, count, null, 0);
                    destination.Write(buffer, 0, count);
                }
                sha.TransformFinalBlock(buffer, 0, 0);
                if (total != expected.Size || BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant() != expected.Sha256)
                    throw new UpdateRejectedException("The content of the update does not match its description, so it was refused.");
            }
        }

        private static Version InstalledVersion(string target)
        {
            return VersionOf(Path.Combine(target, VersionFile));
        }

        private static Version VersionOf(string packageJson)
        {
            MatchCollection found = Regex.Matches(File.ReadAllText(packageJson), "\"version\"\\s*:\\s*\"([^\"]*)\"");
            if (found.Count != 1 || !VersionPattern.IsMatch(found[0].Groups[1].Value))
                throw new UpdateRejectedException("The version of Urban Flow could not be read. Please use the installer.");
            return new Version(found[0].Groups[1].Value);
        }

        // ---- installing --------------------------------------------------------------------------------------------
        // The old files are moved aside, not overwritten. The journal says what was going to happen. As long as it
        // exists, the update did not finish, and Rollback() brings the old version back, also after a power cut.

        private static string Full(string root, string path)
        {
            string result;
            if (!Program.IsSafeZipEntry(path, root, out result)) throw new InvalidDataException();
            return result;
        }

        private static void Install(string target, string work, Manifest manifest, Action<int, string> progress)
        {
            List<string> order = manifest.Files.Select(f => f.Path).Where(p => !p.Equals(VersionFile, StringComparison.OrdinalIgnoreCase)).ToList();
            order.Add(VersionFile);  // last: the version changes when everything else is in place
            StringBuilder journal = new StringBuilder();
            foreach (string path in order)
            {
                string destination = Full(target, path);
                if (Program.HasReparsePointInPath(destination, target) || Directory.Exists(destination)
                    || (File.Exists(destination) && (File.GetAttributes(destination) & FileAttributes.ReparsePoint) != 0))
                    throw new UpdateRejectedException("The installation folder contains a link, so the update was not installed.");
                journal.Append(File.Exists(destination) ? "R " : "N ").Append(path).Append('\n');
            }
            string partial = Path.Combine(work, "journal.partial");
            using (FileStream stream = new FileStream(partial, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                byte[] data = new UTF8Encoding(false).GetBytes(journal.ToString());
                stream.Write(data, 0, data.Length);
                stream.Flush(true);
            }
            File.Move(partial, Path.Combine(work, "journal.txt"));
            try
            {
                int done = 0;
                foreach (string path in order)
                {
                    string destination = Full(target, path), old = Full(Path.Combine(work, "old"), path);
                    Directory.CreateDirectory(Path.GetDirectoryName(destination));
                    if (File.Exists(destination))
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(old));
                        File.Move(destination, old);
                    }
                    File.Move(Full(Path.Combine(work, "new"), path), destination);
                    if (progress != null) progress(90 + (++done * 9) / order.Count, path);
                }
                File.Delete(Path.Combine(work, "journal.txt"));  // from here on the new version counts
            }
            catch (Exception)
            {
                try { Rollback(target, work); }
                catch (Exception)
                {
                    throw new UpdateRejectedException("The update could not be installed and a file is still in use. Restart the computer, then start this update again. It first restores the version you had.");
                }
                throw new UpdateRejectedException("The update could not be installed. The version you had is still there. Close Urban Flow and try again.");
            }
        }

        private static void Rollback(string target, string work)
        {
            string journal = Path.Combine(work, "journal.txt");
            foreach (string line in File.ReadAllText(journal, Encoding.UTF8).Split(new char[] { '\n' }, StringSplitOptions.RemoveEmptyEntries))
            {
                string path = line.Substring(2);
                if (!IsAllowedPath(path)) throw new InvalidDataException();
                string destination = Full(target, path), old = Full(Path.Combine(work, "old"), path);
                bool ours = !File.Exists(Full(Path.Combine(work, "new"), path));  // the new file has left the work folder
                if (File.Exists(old) || (line[0] == 'N' && ours))
                {
                    if (File.Exists(destination))
                    {
                        File.SetAttributes(destination, FileAttributes.Normal);
                        File.Delete(destination);
                    }
                    if (File.Exists(old)) File.Move(old, destination);
                }
            }
            File.Delete(journal);
        }

        private static void Recover(string target)
        {
            string work = Path.Combine(target, WorkName);
            if (!Directory.Exists(work)) return;
            if (File.Exists(Path.Combine(work, "journal.txt"))) Rollback(target, work);
            DeleteFolder(work);
            if (Directory.Exists(work))  // for example an updater.exe that was replaced and is still running
                throw new UpdateRejectedException("Files of the last update are still in use. Restart the computer, then try again.");
        }

        private static void DeleteFolder(string folder)
        {
            try
            {
                if (!Directory.Exists(folder)) return;
                foreach (string file in Directory.GetFiles(folder, "*", SearchOption.AllDirectories)) File.SetAttributes(file, FileAttributes.Normal);
                Directory.Delete(folder, true);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    public static class Program
    {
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

                // Restrict post-update lookup to the specified installation to avoid launching an unrelated instance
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

        public static int ExtractArchiveSafely(ZipArchive zip, string targetDir, Action<int, string> progress = null, bool strict = false)
        {
            int total = zip.Entries.Count;
            int extractedCount = 0;
            int done = 0;

            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string fullDestPath;
                if (!IsSafeZipEntry(entry.FullName, targetDir, out fullDestPath))
                {
                    if (strict) throw new System.IO.InvalidDataException(string.Format("Unsafe archive entry: {0}", entry.FullName));
                    continue;
                }

                if (HasReparsePointInPath(fullDestPath, targetDir))
                {
                    if (strict) throw new System.IO.InvalidDataException(string.Format("Destination lies beneath reparse point: {0}", entry.FullName));
                    continue;
                }

                if (string.IsNullOrEmpty(entry.Name) || entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                {
                    // Directory entry
                    if (!Directory.Exists(fullDestPath))
                    {
                        Directory.CreateDirectory(fullDestPath);
                    }
                }
                else
                {
                    string dir = Path.GetDirectoryName(fullDestPath);
                    if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                    {
                        Directory.CreateDirectory(dir);
                    }

                    if (File.Exists(fullDestPath))
                    {
                        FileInfo fi = new FileInfo(fullDestPath);
                        if ((fi.Attributes & FileAttributes.ReparsePoint) != 0)
                        {
                            try
                            {
                                fi.Delete();
                            }
                            catch
                            {
                                // If the reparse point cannot be removed, skip extraction to prevent redirecting writes
                                continue;
                            }
                        }
                        else
                        {
                            try
                            {
                                File.SetAttributes(fullDestPath, FileAttributes.Normal);
                            }
                            catch { }
                        }
                    }

                    entry.ExtractToFile(fullDestPath, true);
                    extractedCount++;
                }

                done++;
                if (progress != null && total > 0)
                {
                    int pct = 50 + (int)((done / (float)total) * 40);
                    progress(Math.Min(90, pct), entry.Name);
                }
            }

            return extractedCount;
        }

        /// <summary>The package named on the command line, or one that is built into this program. Null if there is none.</summary>
        private static Stream OpenPackage(string[] args)
        {
            if (args != null && args.Length > 0)
            {
                // Others may read the file, but nobody can change it while it is checked and installed
                return new FileStream(args[0], FileMode.Open, FileAccess.Read, FileShare.Read);
            }
            return Assembly.GetExecutingAssembly().GetManifestResourceStream("update_payload.zip");
        }

        /// <summary>The key is a part of this program. It is never read from a file or from the package.</summary>
        private static string ReadPublicKey()
        {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("update_public_key.xml"))
            {
                if (stream == null) return null;
                using (StreamReader reader = new StreamReader(stream)) return reader.ReadToEnd();
            }
        }

        [STAThread]
        public static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string targetDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs",
                "Urban Flow"
            );

            // Fallback check in current folder if portable
            string currentDir = AppDomain.CurrentDomain.BaseDirectory;
            if (File.Exists(Path.Combine(currentDir, "frontend", "package.json")))
            {
                targetDir = currentDir;
            }

            Form form = new Form
            {
                Text = "Urban Flow - Application Update",
                Size = new Size(500, 260),
                StartPosition = FormStartPosition.CenterScreen,
                FormBorderStyle = FormBorderStyle.FixedDialog,
                MaximizeBox = false,
                MinimizeBox = false,
                BackColor = Color.FromArgb(12, 14, 18),
                ForeColor = Color.FromArgb(240, 242, 245)
            };

            try
            {
                form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
            catch { }

            Label lblTitle = new Label
            {
                Text = "Urban Flow Update",
                Font = new Font("Segoe UI", 16, FontStyle.Bold),
                ForeColor = Color.FromArgb(245, 190, 40),
                Location = new Point(25, 20),
                Size = new Size(450, 32)
            };
            form.Controls.Add(lblTitle);

            Label lblStatus = new Label
            {
                Text = "Applying latest 4-Direction Video and AI tracking update...",
                Font = new Font("Segoe UI", 9.5f),
                ForeColor = Color.FromArgb(160, 170, 185),
                Location = new Point(28, 58),
                Size = new Size(440, 40)
            };
            form.Controls.Add(lblStatus);

            ProgressBar progress = new ProgressBar
            {
                Location = new Point(28, 110),
                Size = new Size(430, 20),
                Style = ProgressBarStyle.Continuous,
                Value = 10
            };
            form.Controls.Add(progress);

            Button btnClose = new Button
            {
                Text = "Updating...",
                Enabled = false,
                Location = new Point(348, 160),
                Size = new Size(110, 34),
                BackColor = Color.FromArgb(30, 36, 46),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            btnClose.Click += (s, e) => form.Close();
            form.Controls.Add(btnClose);

            form.Shown += (s, e) =>
            {
                Thread updateThread = new Thread(() =>
                {
                    try
                    {
                        // 1. Check the package, 2. close the running app, 3. install. A refused package changes nothing.
                        form.Invoke((MethodInvoker)delegate
                        {
                            lblStatus.Text = "Checking the update...";
                            progress.Value = 25;
                        });

                        using (Stream package = OpenPackage(args))
                        {
                            UpdatePackage.Apply(package, targetDir, ReadPublicKey(), (pct, entryName) =>
                            {
                                form.Invoke((MethodInvoker)delegate { progress.Value = pct; });
                            }, () =>
                            {
                                form.Invoke((MethodInvoker)delegate { lblStatus.Text = "Closing active Urban Flow instances..."; });
                                try
                                {
                                    // Only programs of this installation: others can have the same names (UF-16)
                                    string folder = Path.GetFullPath(targetDir).TrimEnd('\\') + "\\";
                                    foreach (string name in new string[] { "Urban Flow", "electron" })
                                    {
                                        foreach (Process p in Process.GetProcessesByName(name))
                                        {
                                            try
                                            {
                                                if (!p.MainModule.FileName.StartsWith(folder, StringComparison.OrdinalIgnoreCase)) continue;
                                                p.CloseMainWindow();
                                                if (!p.WaitForExit(1000) && name == "electron") p.Kill();
                                                p.WaitForExit(1000);
                                            }
                                            catch { }
                                        }
                                    }
                                }
                                catch { }
                            });
                        }

                        form.Invoke((MethodInvoker)delegate
                        {
                            progress.Value = 100;
                            lblStatus.Text = "Update applied successfully! Launching Urban Flow...";
                            lblStatus.ForeColor = Color.FromArgb(46, 213, 115);
                            btnClose.Text = "Launch";
                            btnClose.Enabled = true;
                        });

                        Thread.Sleep(800);

                        // 4. Launch updated application via bundled Electron runtime
                        if (!LaunchElectron(targetDir))
                        {
                            MessageBox.Show(
                                "Urban Flow update was successfully applied, but the Electron runtime was not found.\n\n" +
                                "Expected location:\n" + Path.Combine(targetDir, "frontend", "node_modules", "electron", "dist", "electron.exe") + "\n\n" +
                                "Please launch Urban Flow from your Desktop shortcut or reinstall using 'Urban Flow Setup.exe'.",
                                "Urban Flow Update",
                                MessageBoxButtons.OK,
                                MessageBoxIcon.Warning
                            );
                        }

                        form.Invoke((MethodInvoker)delegate { form.Close(); });
                    }
                    catch (Exception ex)
                    {
                        Environment.ExitCode = 1;
                        form.Invoke((MethodInvoker)delegate
                        {
                            progress.Value = 0;
                            lblStatus.Text = ex is UpdateRejectedException ? ex.Message : "The update could not be installed. Please try again or use the installer.";
                            lblStatus.ForeColor = Color.FromArgb(235, 77, 75);
                            btnClose.Text = "Close";
                            btnClose.Enabled = true;
                        });
                    }
                });
                updateThread.IsBackground = true;
                updateThread.Start();
            };

            Application.Run(form);
        }
    }
}
