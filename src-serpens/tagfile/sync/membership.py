from uuid import UUID

from cryptography.exceptions import InvalidSignature

from .identity import fingerprint, public_key, verify
from .transfer import validate_digest


def uuid_string(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("UUID 格式无效")
    return value


def writer_state(value):
    return {
        "actors": value.get("actors", {device: device for device in value["members"]}),
        "writers": value.get("writers", {device: device for device in value["members"]}),
        "sealed": value.get("sealed", value["revoked"]),
        "bootstrap": value.get("bootstrap", {}),
    }


def issue(device, workspace_id, version, members, revoked, writers):
    value = {"workspaceId": uuid_string(workspace_id), "version": version, "owner": device.device_id,
             "members": members, "revoked": revoked, **writers}
    return {"value": value, "signature": device.sign(value)}


def validate(document, owner_certificate, workspace_id):
    try:
        value = document["value"]
        members = value["members"]
        revoked = value["revoked"]
        owner = value["owner"]
        if (value["workspaceId"] != uuid_string(workspace_id)
                or owner != fingerprint(public_key(owner_certificate)) or owner not in members or owner in revoked
                or type(value["version"]) is not int or value["version"] < 1
                or not isinstance(members, dict) or not isinstance(revoked, dict) or len(members) > 128
                or len(revoked) > 128):
            raise ValueError
        for device, certificate in members.items():
            if device != fingerprint(public_key(certificate)):
                raise ValueError
        for device, sequence in revoked.items():
            validate_digest(device)
            if type(sequence) is not int or sequence < 0 or device not in members:
                raise ValueError
        state = writer_state(value)
        actors, writers, sealed, bootstrap = (state[key] for key in ("actors", "writers", "sealed", "bootstrap"))
        if (set(actors) != set(members) or len(writers) > 128
                or any(writers.get(actor) != device for device, actor in actors.items())
                or any(device not in members for device in writers.values())
                or any(actor not in writers or type(sequence) is not int or sequence < 0
                       for actor, sequence in sealed.items())
                or any(device not in members or type(epoch) is not int or not 0 < epoch <= value["version"]
                       for device, epoch in bootstrap.items())):
            raise ValueError
        for actor in writers:
            validate_digest(actor)
        verify(owner_certificate, value, document["signature"])
    except (InvalidSignature, AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError("空间成员名单无效") from error
    return value


def active(document, device_id):
    value = document["value"]
    return device_id in value["members"] and device_id not in value["revoked"]
