import hashlib
import os
import sys
import zlib
from pathlib import Path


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

    else:
        raise RuntimeError(f"Unknown command #{command}")


if __name__ == "__main__":
    main()
