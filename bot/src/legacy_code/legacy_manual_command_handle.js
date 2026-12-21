export async function manual_command_handle(message) {
  if (message.content === "update")
		/*
		Get Live Update from the console.
		Check if the latest output from the OCI Script outputs an error to notify the user.
		*/ {

  }

  else if (found_command && message.channel.type != ChannelType.DM)
  // check if the command is found AND if it is a SERVER-ONLY command or not

  {
    processor(message, found_command)
  }
  else if (found_command && message.channel.type == ChannelType.DM)
  // check if the command is found AND if it is a CLIENT-ONLY command or not

  {
    // does nothing lol  
  }


}

function processor(message) {
  const [cmd, ...args] = message.content.slice(1).split(" ");


}
