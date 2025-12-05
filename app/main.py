import hashlib
import os
import sys
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path


def write_blob(file_path):
    """Write a file as a blob object and return its SHA-1 hash."""
    with open(file_path, "rb") as f:
        file_content = f.read()

    # Create the git object format
    header = f"blob {len(file_content)}\0".encode("utf-8")
    full_content = header + file_content

    sha1_hash = hashlib.sha1(full_content).hexdigest()

    # Compress the content
    compressed_content = zlib.compress(full_content)

    # Store the object in .git/objects
    object_dir = sha1_hash[:2]
    object_file = sha1_hash[2:]
    object_path = Path(".git") / "objects" / object_dir
    object_path.mkdir(parents=True, exist_ok=True)
    with open(object_path / object_file, "wb") as obj_file:
        obj_file.write(compressed_content)

    return sha1_hash


def write_tree(directory="."):
    """Recursively write a directory as a tree object and return its SHA-1 hash."""
    entries = []

    # Iterate through the directory
    dir_path = Path(directory)
    for item in sorted(dir_path.iterdir()):
        # Skip .git directory
        if item.name == ".git":
            continue

        if item.is_file():
            # Write file as blob
            sha = write_blob(item)
            # Mode for regular files is 100644
            mode = "100644"
            entries.append((mode, item.name, sha))
        elif item.is_dir():
            # Recursively write subdirectory as tree
            sha = write_tree(str(item))
            # Mode for directories is 40000
            mode = "40000"
            entries.append((mode, item.name, sha))

    # Build tree object content
    tree_content = b""
    for mode, name, sha in entries:
        # Format: <mode> <name>\0<20_byte_sha>
        entry = f"{mode} {name}".encode("utf-8")
        entry += b"\x00"
        # Convert hex SHA to 20 bytes
        entry += bytes.fromhex(sha)
        tree_content += entry

    # Create tree object with header
    header = f"tree {len(tree_content)}\0".encode("utf-8")
    full_content = header + tree_content

    # Calculate SHA-1 hash
    sha1_hash = hashlib.sha1(full_content).hexdigest()

    # Compress and store the tree object
    compressed_content = zlib.compress(full_content)
    object_dir = sha1_hash[:2]
    object_file = sha1_hash[2:]
    object_path = Path(".git") / "objects" / object_dir
    object_path.mkdir(parents=True, exist_ok=True)
    with open(object_path / object_file, "wb") as obj_file:
        obj_file.write(compressed_content)

    return sha1_hash


def read_object(sha, git_dir=".git"):
    """Read and decompress a git object, returning (type, content)."""
    object_dir = sha[:2]
    object_file = sha[2:]
    object_path = Path(git_dir) / "objects" / object_dir / object_file

    if not object_path.exists():
        raise ValueError(f"Object {sha} not found")

    compressed_content = object_path.read_bytes()
    decompressed_content = zlib.decompress(compressed_content)

    # Parse header
    null_byte_index = decompressed_content.index(b"\x00")
    header = decompressed_content[:null_byte_index].decode("utf-8")
    obj_type, size = header.split(" ", 1)
    content = decompressed_content[null_byte_index + 1 :]

    return obj_type, content


def checkout_tree(tree_sha, target_dir, git_dir=".git"):
    """Recursively checkout a tree object to the target directory."""
    obj_type, content = read_object(tree_sha, git_dir)

    if obj_type != "tree":
        raise ValueError(f"Expected tree object, got {obj_type}")

    # Parse tree entries
    pos = 0
    while pos < len(content):
        # Find null byte
        null_pos = content.index(b"\x00", pos)

        # Extract mode and name
        mode_and_name = content[pos:null_pos].decode("utf-8")
        mode, name = mode_and_name.split(" ", 1)

        # Extract SHA
        sha_bytes = content[null_pos + 1 : null_pos + 21]
        sha = sha_bytes.hex()

        # Create path
        item_path = Path(target_dir) / name

        if mode == "40000":  # Directory
            item_path.mkdir(parents=True, exist_ok=True)
            checkout_tree(sha, item_path, git_dir)
        else:  # File
            _, file_content = read_object(sha, git_dir)
            item_path.write_bytes(file_content)
            # Set permissions if needed
            if mode == "100755":
                os.chmod(item_path, 0o755)

        pos = null_pos + 21


def clone_repository(repo_url, target_dir):
    """Clone a git repository from the given URL to the target directory."""
    target_path = Path(target_dir)
    target_path.mkdir(parents=True, exist_ok=True)

    # Initialize git directory
    git_dir = target_path / ".git"
    git_dir.mkdir(exist_ok=True)
    (git_dir / "objects").mkdir(exist_ok=True)
    (git_dir / "refs").mkdir(exist_ok=True)

    # Discover refs
    refs_url = f"{repo_url}/info/refs?service=git-upload-pack"
    print(f"Discovering refs from {refs_url}", file=sys.stderr)

    with urllib.request.urlopen(refs_url) as response:
        refs_data = response.read().decode("utf-8")

    # Parse refs (pkt-line format)
    lines = refs_data.strip().split("\n")
    refs = {}
    head_ref = None

    for line in lines:
        if not line or line.startswith("#"):
            continue
        # Remove pkt-line length prefix (first 4 chars)
        if len(line) > 4:
            line = line[4:]

        # Parse ref line
        parts = line.split("\x00")
        if parts:
            ref_info = parts[0].strip()
            if ref_info:
                tokens = ref_info.split()
                if len(tokens) >= 2:
                    sha, ref_name = tokens[0], tokens[1]
                    refs[ref_name] = sha

                    # Check for HEAD symref in capabilities
                    if len(parts) > 1:
                        for cap in parts[1].split():
                            if cap.startswith("symref=HEAD:"):
                                # Format is "symref=HEAD:refs/heads/main"
                                head_ref = cap.split("=", 1)[1].split(":", 1)[1]

    # Get HEAD commit SHA
    if head_ref and head_ref in refs:
        head_sha = refs[head_ref]
    elif "HEAD" in refs:
        head_sha = refs["HEAD"]
    elif "refs/heads/main" in refs:
        head_sha = refs["refs/heads/main"]
    elif "refs/heads/master" in refs:
        head_sha = refs["refs/heads/master"]
    else:
        raise ValueError("Could not determine HEAD commit")

    print(f"HEAD commit: {head_sha}", file=sys.stderr)

    # Request packfile
    pack_url = f"{repo_url}/git-upload-pack"
    want_line = f"0032want {head_sha}\n00000009done\n"

    req = urllib.request.Request(
        pack_url,
        data=want_line.encode("utf-8"),
        headers={"Content-Type": "application/x-git-upload-pack-request"},
    )

    with urllib.request.urlopen(req) as response:
        pack_data = response.read()

    # Skip NAK response if present
    if pack_data.startswith(b"0008NAK\n"):
        pack_data = pack_data[8:]

    # Parse and unpack packfile
    unpack_packfile(pack_data, git_dir)

    # Update HEAD
    if head_ref:
        (git_dir / "HEAD").write_text(f"ref: {head_ref}\n")
    else:
        (git_dir / "HEAD").write_text(head_sha + "\n")

    # Update refs
    for ref_name, sha in refs.items():
        if ref_name.startswith("refs/"):
            ref_path = git_dir / ref_name
            ref_path.parent.mkdir(parents=True, exist_ok=True)
            ref_path.write_text(sha + "\n")

    # Checkout working tree
    commit_type, commit_content = read_object(head_sha, str(git_dir))
    if commit_type != "commit":
        raise ValueError(f"Expected commit object, got {commit_type}")

    # Extract tree SHA from commit
    commit_lines = commit_content.decode("utf-8").split("\n")
    tree_sha = None
    for line in commit_lines:
        if line.startswith("tree "):
            tree_sha = line.split()[1]
            break

    if not tree_sha:
        raise ValueError("Could not find tree in commit")

    # Checkout the tree
    checkout_tree(tree_sha, target_path, str(git_dir))

    print(f"Cloned repository to {target_dir}", file=sys.stderr)


def unpack_packfile(pack_data, git_dir):
    """Unpack a git packfile and store objects."""
    import struct

    # Verify PACK signature
    if pack_data[:4] != b"PACK":
        raise ValueError("Invalid packfile signature")

    version = struct.unpack(">I", pack_data[4:8])[0]
    num_objects = struct.unpack(">I", pack_data[8:12])[0]

    print(
        f"Unpacking {num_objects} objects from packfile (version {version})",
        file=sys.stderr,
    )

    pos = 12

    for i in range(num_objects):
        if pos >= len(pack_data) - 20:  # Leave room for checksum
            break

        # Read object header
        byte = pack_data[pos]
        obj_type = (byte >> 4) & 0x07
        size = byte & 0x0F
        shift = 4
        pos += 1

        while byte & 0x80:
            if pos >= len(pack_data):
                break
            byte = pack_data[pos]
            size |= (byte & 0x7F) << shift
            shift += 7
            pos += 1

        # Handle deltified objects (types 6 and 7)
        base_sha = None
        if obj_type == 6:  # OFS_DELTA
            # Read negative offset
            offset_byte = pack_data[pos]
            offset = offset_byte & 0x7F
            pos += 1
            while offset_byte & 0x80:
                offset_byte = pack_data[pos]
                offset = ((offset + 1) << 7) | (offset_byte & 0x7F)
                pos += 1
        elif obj_type == 7:  # REF_DELTA
            # Read base object SHA (20 bytes)
            base_sha = pack_data[pos : pos + 20].hex()
            pos += 20

        # Decompress object data using a larger buffer approach
        decompressor = zlib.decompressobj()
        decompressed = b""

        # Decompress in larger chunks for efficiency
        max_chunk_size = min(4096, len(pack_data) - pos)
        while max_chunk_size > 0:
            try:
                remaining_data = pack_data[pos : pos + max_chunk_size]
                chunk = decompressor.decompress(remaining_data)
                decompressed += chunk

                # Calculate how much input was consumed
                consumed = max_chunk_size - len(decompressor.unused_data)
                pos += consumed

                # If there's unused data, we've finished this object
                if decompressor.unused_data:
                    break

                # Check if we're done
                if decompressor.eof:
                    break

                # Prepare next chunk
                max_chunk_size = min(4096, len(pack_data) - pos)
            except zlib.error as e:
                print(f"Decompression error at position {pos}: {e}", file=sys.stderr)
                break

        # For delta objects, we need to apply the delta
        # For now, skip delta objects (type 6 and 7)
        if obj_type in [6, 7]:
            continue

        # Determine object type name
        type_map = {1: "commit", 2: "tree", 3: "blob", 4: "tag"}
        obj_type_name = type_map.get(obj_type, "unknown")

        if obj_type_name == "unknown":
            continue

        # Create git object
        header = f"{obj_type_name} {len(decompressed)}\0".encode("utf-8")
        full_content = header + decompressed
        sha = hashlib.sha1(full_content).hexdigest()

        # Store object
        compressed = zlib.compress(full_content)
        obj_dir = Path(git_dir) / "objects" / sha[:2]
        obj_dir.mkdir(parents=True, exist_ok=True)
        (obj_dir / sha[2:]).write_bytes(compressed)


def main():
    # You can use print statements as follows for debugging, they'll be visible when running tests.
    print("Logs from your program will appear here!", file=sys.stderr)

    command = sys.argv[1]
    if command == "init":
        os.mkdir(".git")
        os.mkdir(".git/objects")
        os.mkdir(".git/refs")
        with open(".git/HEAD", "w") as f:
            f.write("ref: refs/heads/main\n")
        print("Initialized git directory")
    elif command == "cat-file":
        # /path/to/your_program.sh cat-file -p 3b18e512dba79e4c8300dd08aeb37f8e728b8dad
        object_hash = sys.argv[3]
        object_dir = object_hash[:2]
        object_file = object_hash[2:]
        object_path = Path(".git") / "objects" / object_dir / object_file
        if object_path.exists():
            # Read and decompress the object
            compressed_content = object_path.read_bytes()
            decompressed_content = zlib.decompress(compressed_content)

            # Git objects have format: "blob <size>\0<content>"
            # Split at the null byte to separate header from content
            null_byte_index = decompressed_content.index(b"\x00")
            content = decompressed_content[null_byte_index + 1 :]

            # Print the content (decode to string if it's text)
            print(content.decode("utf-8"), end="")
        else:
            print(f"Object {object_hash} not found", file=sys.stderr)
            sys.exit(1)
    elif command == "hash-object":
        # /path/to/your_program.sh hash-object -w hello.txt
        file_path = sys.argv[3]
        with open(file_path, "rb") as f:
            file_content = f.read()

        # Create the git object format
        header = f"blob {len(file_content)}\0".encode("utf-8")
        full_content = header + file_content

        sha1_hash = hashlib.sha1(full_content).hexdigest()

        # Compress the content
        compressed_content = zlib.compress(full_content)

        # Store the object in .git/objects
        object_dir = sha1_hash[:2]
        object_file = sha1_hash[2:]
        object_path = Path(".git") / "objects" / object_dir
        object_path.mkdir(parents=True, exist_ok=True)
        with open(object_path / object_file, "wb") as obj_file:
            obj_file.write(compressed_content)

        print(sha1_hash)
    elif command == "ls-tree":
        # /path/to/your_program.sh ls-tree --name-only <tree_sha>
        name_only = "--name-only" in sys.argv
        tree_hash = sys.argv[-1]  # Last argument is the tree hash

        # Read the tree object
        object_dir = tree_hash[:2]
        object_file = tree_hash[2:]
        object_path = Path(".git") / "objects" / object_dir / object_file

        if not object_path.exists():
            print(f"Tree object {tree_hash} not found", file=sys.stderr)
            sys.exit(1)

        # Decompress the tree object
        compressed_content = object_path.read_bytes()
        decompressed_content = zlib.decompress(compressed_content)

        # Parse the tree object header: "tree <size>\0"
        null_byte_index = decompressed_content.index(b"\x00")
        header = decompressed_content[:null_byte_index].decode("utf-8")

        # Verify it's a tree object
        if not header.startswith("tree "):
            print(f"Object {tree_hash} is not a tree", file=sys.stderr)
            sys.exit(1)

        # Parse entries after the header
        entries_data = decompressed_content[null_byte_index + 1 :]
        entries = []

        pos = 0
        while pos < len(entries_data):
            # Find the null byte that separates mode+name from SHA
            null_pos = entries_data.index(b"\x00", pos)

            # Extract mode and name
            mode_and_name = entries_data[pos:null_pos].decode("utf-8")
            mode, name = mode_and_name.split(" ", 1)

            # Extract the 20-byte SHA (comes right after the null byte)
            sha_bytes = entries_data[null_pos + 1 : null_pos + 21]
            sha_hex = sha_bytes.hex()

            entries.append({"mode": mode, "name": name, "sha": sha_hex})

            # Move position past this entry
            pos = null_pos + 21

        # Print entries (they're already sorted in the tree object)
        for entry in entries:
            if name_only:
                print(entry["name"])
            else:
                print(f"{entry['mode']} {entry['name']} {entry['sha']}")
    elif command == "write-tree":
        # /path/to/your_program.sh write-tree
        tree_sha = write_tree(".")
        print(tree_sha)
    elif command == "commit-tree":
        # /path/to/your_program.sh commit-tree <tree_sha> -p <commit_sha> -m <message>
        tree_sha = sys.argv[2]

        # Parse command line arguments
        parent_sha = None
        message = None

        i = 3
        while i < len(sys.argv):
            if sys.argv[i] == "-p":
                parent_sha = sys.argv[i + 1]
                i += 2
            elif sys.argv[i] == "-m":
                message = sys.argv[i + 1]
                i += 2
            else:
                i += 1

        # Build commit object content
        commit_content = f"tree {tree_sha}\n"

        if parent_sha:
            commit_content += f"parent {parent_sha}\n"

        # Author and committer information (hardcoded as per requirements)
        author_name = "John Doe"
        author_email = "john@example.com"
        timestamp = int(time.time())
        timezone = "+0000"

        author_line = f"author {author_name} <{author_email}> {timestamp} {timezone}\n"
        committer_line = (
            f"committer {author_name} <{author_email}> {timestamp} {timezone}\n"
        )

        commit_content += author_line
        commit_content += committer_line
        commit_content += "\n"  # Blank line before message

        if message:
            commit_content += message + "\n"

        # Convert to bytes
        commit_bytes = commit_content.encode("utf-8")

        # Create commit object with header
        header = f"commit {len(commit_bytes)}\0".encode("utf-8")
        full_content = header + commit_bytes

        # Calculate SHA-1 hash
        sha1_hash = hashlib.sha1(full_content).hexdigest()

        # Compress and store the commit object
        compressed_content = zlib.compress(full_content)
        object_dir = sha1_hash[:2]
        object_file = sha1_hash[2:]
        object_path = Path(".git") / "objects" / object_dir
        object_path.mkdir(parents=True, exist_ok=True)
        with open(object_path / object_file, "wb") as obj_file:
            obj_file.write(compressed_content)

        print(sha1_hash)
    elif command == "clone":
        # /path/to/your_program.sh clone <repo_url> <target_dir>
        repo_url = sys.argv[2]
        target_dir = sys.argv[3]
        clone_repository(repo_url, target_dir)
    else:
        raise RuntimeError(f"Unknown command #{command}")


if __name__ == "__main__":
    main()
