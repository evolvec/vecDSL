# Error codes

Every error has a code and a message. When an engine refused something, its own message is part of the error. The codes are
the same in Python, TypeScript and Java, and `code` on the error object holds them.

"Try again" says whether the same call can succeed later without a change.

## The program

| code | meaning | what to do | try again |
|---|---|---|---|
| `VP000` | the program has a syntax error | correct the place that the message names | no |
| `VV000` | the program breaks a rule of the language | the message names the rule | no |
| `VV001` | a name is used that the program does not declare | correct the name, or add the declaration | no |
| `VV002` | the program was made for another version of the language | use matching versions of the packages | no |

## What the engine supports

| code | meaning | what to do | try again |
|---|---|---|---|
| `VC001` | the engine does not have this feature | change the statement, or choose another engine; the [Capability Matrix](https://evolvec.github.io/vecDSL/) compares them | no |
| `VC002` | the engine has the feature, but vecDSL does not support it there yet | as above | no |
| `VC003` | the engine has the feature, but not with this value | the message names the value and often an alternative | no |
| `VC004` | the line `targets [...]` of the program leaves this engine out | add the engine to the line | no |
| `VC005` | the driver of the engine is missing | install it, for example `vecdsl[qdrant]` | no |
| `VC006` | vecDSL would reach the result with several calls, and your connection does not allow that | allow it with the option `concealed`, or change the statement | no |
| `VC007` | the driver cannot do this, for example cancel a running statement or write in read-only mode | the message names the operation | no |

## Values

| code | meaning | what to do | try again |
|---|---|---|---|
| `VB001` | there is no parameter with this name | compare it with the `param` lines of the program | no |
| `VB002` | the value has the wrong type | the message names the expected type | no |
| `VB003` | a parameter has no value and no default | call `bind` before `execute` | no |
| `VB004` | an environment variable of the program is not set | set it | no |
| `VB005` | the vector has the wrong length | use the length that the collection declares with `dim` | no |

## Connection

| code | meaning | what to do | try again |
|---|---|---|---|
| `VN000` | the engine cannot be reached, or it refuses the user or key | check the address, the server and the environment variable of the password | yes |
| `VN001` | the connection was lost or closed | connect again | yes |
| `VN002` | a password or key stands in the address, the options or the program | put it into an environment variable | no |
| `VN003` | the engine's client library has a version that the driver does not support | install the driver into an environment of its own | no |
| `VN004` | `wrap` got an object that is not the engine's client | pass the client that the driver's page names | no |

## The engine

| code | meaning | what to do | try again |
|---|---|---|---|
| `VE000` | the engine reports an error | read its message | no |
| `VE001` | the engine is overloaded or limits the rate | wait and repeat | yes |
| `VE002` | something exists already, or the record changed in the meantime | drop it first, or use `if-exists` and `if-not-exists` | no |
| `VE003` | the collection, index or alias does not exist | create it, or correct the name | no |

## Time

| code | meaning | what to do | try again |
|---|---|---|---|
| `VT000` | the statement took too long | raise the timeout. The engine may still complete a write | yes |
| `VT001` | connecting took too long | check the network and the server | yes |
| `VT002` | the statement was cancelled by your program | nothing | yes |

## State and internal errors

| code | meaning | what to do | try again |
|---|---|---|---|
| `VS000` | the connection, statement or result is closed | keep it open while you use it | no |
| `VS001` | the rows were read already | read them once and keep them in a list | no |
| `VI000` | an internal error, most often: the toolchain was not found | install `vecdsl-toolchain`, or Java 21 with `VECDSL_CLI_JAR`; otherwise please [report it](../.github/SUPPORT.md) | no |

In code:

```python
from vecdsl import vdbc

try:
    connection.prepare(program).execute()
except vdbc.Error as error:
    print(error.code, error)
```
