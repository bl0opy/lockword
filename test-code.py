
class Person:
    def __init__(self, name, age):
        self.name = name
        self.age = age
        self.motion = True

    # @lock
    def greet(name):
        print(f"Hey {name}, I'm {NAME}")

    def birthday():
        global AGE
        AGE += 1


# @lock-start
greet("Anvi")
birthday()
print(AGE)
# @lock-end
