from tree_sitter import Language, Parser
import tree_sitter_python as tspython
from pathlib import Path

PY = Language(tspython.language())
parser = Parser(PY)


from collections import deque


def show(root):
    stack = deque([(root, 0, None)])

    while stack:

        function_flag = False
        region_flag = False

        saved = b""

        node, depth, field = stack.pop()  # grab the first node

        if node.type in ("comment"):
            # if we see a flag
            text = node.text.decode().strip()
            if text == "# @lock":
                # for entire function, method, or class
                if not function_flag:
                    function_flag = True    # start recording this function


            elif text ==  "# @lock-start":
                # for region start
                pass


            elif text == "# @lock-end"
                # for region end
                pass


            else:
                # just some comment the programmer wrote - not related
                pass
            




        children = []
        for i, child in enumerate(node.children):
            if child.is_named:
                children.append((child, depth + 1, node.field_name_for_child(i)))

        # stack pops from the end, so push children last-to-first to print them in order
        stack.extend(reversed(children))


# src = b"""def greet(name):\n    return name\ndef bye(name):\n    return f"bye {name}" """

src = Path("test-code.py").read_bytes()

root = parser.parse(src).root_node

show(root)

# # functions
# print("functions")
# for c in root.children:
#     if c.type == "function_definition":
#         name_node = c.child_by_field_name("name")
#         print(name_node.text.decode())

# print()

# #
# print("comments")
# for c in root.children:
#     if c.type == "comment":
#         name_node = c.child_by_field_name("body")
#         print(name_node)
#         # print(name_node.text)
