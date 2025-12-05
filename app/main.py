import hashlib
import os
import sys
import time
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
    else:
        raise RuntimeError(f"Unknown command #{command}")


if __name__ == "__main__":
    main()
